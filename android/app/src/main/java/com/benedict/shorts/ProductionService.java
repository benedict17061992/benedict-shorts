package com.benedict.shorts;

import android.app.*;
import android.content.*;
import android.content.pm.ServiceInfo;
import android.database.Cursor;
import android.graphics.*;
import android.media.MediaMetadataRetriever;
import android.media.MediaExtractor;
import android.media.MediaFormat;
import android.net.Uri;
import android.os.*;
import android.provider.MediaStore;
import androidx.media3.common.*;
import androidx.media3.common.util.UnstableApi;
import androidx.media3.common.util.Clock;
import androidx.media3.effect.*;
import androidx.media3.effect.Presentation;
import androidx.media3.transformer.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

@UnstableApi
public class ProductionService extends Service {
 public static volatile boolean running=false;
 private static final int NOTIFICATION=4401;
 private final Handler handler=new Handler(Looper.getMainLooper());
 private final ExecutorService io=Executors.newSingleThreadExecutor();
 private Catalog.Game game;
 private File sourceFile;
 private DownloadManager dm;
 private Transformer transformer;
 private PowerManager.WakeLock wake;
 private volatile boolean stopped;
 private boolean rendering,softwareStarted;
 private volatile java.lang.Process softwareProcess;
 private long id=-1;
 private int lastProgress=-1;
 private String lastStatus="";
 private android.content.SharedPreferences prefs;
 private final Runnable poll=this::pollDownload;
 private final Runnable renderPoll=new Runnable(){public void run(){if(stopped||transformer==null)return;ProgressHolder p=new ProgressHolder();if(transformer.getProgress(p)==Transformer.PROGRESS_STATE_AVAILABLE){report("Renderizando: "+p.progress+"%",p.progress);}handler.postDelayed(this,1000);}};
 @Override public IBinder onBind(Intent intent){return null;}
 @Override public void onCreate(){super.onCreate();prefs=Catalog.prefs(this);dm=(DownloadManager)getSystemService(DOWNLOAD_SERVICE);NotificationManager nm=getSystemService(NotificationManager.class);nm.createNotificationChannel(new NotificationChannel("production","Produção de Shorts",NotificationManager.IMPORTANCE_LOW));}
 private Notification notification(String status,int percent){
  Intent open=new Intent(this,MainActivity.class).setFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP);
  PendingIntent pi=PendingIntent.getActivity(this,1,open,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
  Notification.Builder n=new Notification.Builder(this,"production").setSmallIcon(android.R.drawable.stat_sys_download).setContentTitle(game==null?"Benedict Shorts":game.name()).setContentText(status).setContentIntent(pi).setOnlyAlertOnce(true).setOngoing(true);
  if(percent>=0)n.setProgress(100,percent,false);else n.setProgress(0,0,true);return n.build();
 }
 private void foreground(boolean media){int type=media&&Build.VERSION.SDK_INT>=35?ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROCESSING:ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC;startForeground(NOTIFICATION,notification(media?"Preparando renderização…":"Preparando gameplay…",-1),type);}
 @Override public int onStartCommand(Intent intent,int flags,int startId){
  if(running)return START_STICKY;
  String selected=intent==null?prefs.getString("job",""):intent.getStringExtra("game");
  game=Catalog.get(selected);if(game==null){stopSelf();return START_NOT_STICKY;}
  stopped=false;running=true;
  boolean alternate=intent!=null&&intent.getBooleanExtra("alternate",false);
  if(alternate)prefs.edit().remove("clip:"+game.id()).apply();
  prefs.edit().putString("job",game.id()).putString("selected",game.id()).apply();
  try{foreground(false);PowerManager pm=(PowerManager)getSystemService(POWER_SERVICE);wake=pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"BenedictShorts:production");wake.acquire(4*60*60*1000L);startDownload();}catch(Exception e){fail(e);}
  return START_STICKY;
 }
 private void report(String text,int progress){
  if(stopped)return;if(text.equals(lastStatus)&&progress==lastProgress)return;lastStatus=text;lastProgress=progress;
  prefs.edit().putString("status",text).putInt("progress",progress).apply();
  getSystemService(NotificationManager.class).notify(NOTIFICATION,notification(text,progress));
 }
 private void startDownload(){
  report("Verificando biblioteca própria…",-1);
  io.execute(()->{try{
   Uri own=OwnLibrary.find(this,game);File privateCopy=OwnLibrary.copy(this,game);
   if(own!=null){
    if(!privateCopy.isFile()||privateCopy.length()<100000||!own.toString().equals(prefs.getString("own-copied:"+game.id(),""))){handler.post(()->report("Importando gameplay próprio…",-1));OwnLibrary.importCopy(this,game,own);}
    handler.post(()->{if(stopped)return;sourceFile=privateCopy;prefs.edit().putBoolean("source-own:"+game.id(),true).apply();prepareRender();});
   }else{handler.post(()->{if(stopped)return;sourceFile=Catalog.original(this,game);prefs.edit().putBoolean("source-own:"+game.id(),false).apply();startArchiveDownload();});}
  }catch(Exception e){handler.post(()->fail(e));}});
 }
 private void startArchiveDownload(){
  File file=Catalog.original(this,game);
  id=prefs.getLong("download:"+game.id(),-1);
  if(prefs.getBoolean("ready:"+game.id(),false)&&file.isFile()&&file.length()>100000){prepareRender();return;}
  if(id>=0){handler.post(poll);return;}
  enqueue();
 }
 private void enqueue(){
  File file=Catalog.original(this,game);if(file.exists()&&!file.delete()){fail(new IOException("Não foi possível substituir o arquivo incompleto."));return;}
  try{
   DownloadManager.Request req=new DownloadManager.Request(Uri.parse(game.url())).setTitle(game.name()+" - Gameplay").setDescription("Benedict Shorts / World of Longplays").setMimeType("video/mp4").setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE).setAllowedOverMetered(true).setAllowedOverRoaming(false).setDestinationInExternalFilesDir(this,Environment.DIRECTORY_DOWNLOADS,game.id()+".mp4");
   id=dm.enqueue(req);prefs.edit().putLong("download:"+game.id(),id).putBoolean("ready:"+game.id(),false).apply();report("Download iniciado pelo Android.",-1);handler.post(poll);
  }catch(Exception e){fail(e);}
 }
 private void pollDownload(){
  if(stopped||rendering)return;
  try(Cursor c=dm.query(new DownloadManager.Query().setFilterById(id))){
   if(c==null||!c.moveToFirst()){prefs.edit().remove("download:"+game.id()).apply();id=-1;enqueue();return;}
   int state=c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS)),reason=c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_REASON));
   long bytes=c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR)),total=c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES));
   if(state==DownloadManager.STATUS_SUCCESSFUL){
    File file=Catalog.original(this,game);
    if(!file.isFile()||file.length()<100000||(total>0&&file.length()!=total)){dm.remove(id);prefs.edit().remove("download:"+game.id()).apply();throw new IOException("Arquivo original incompleto.");}
    prefs.edit().putBoolean("ready:"+game.id(),true).apply();prepareRender();return;
   }
   if(state==DownloadManager.STATUS_FAILED){dm.remove(id);prefs.edit().remove("download:"+game.id()).putBoolean("ready:"+game.id(),false).apply();throw new IOException("Download falhou (Android "+reason+"). Toque em Gerar Shorts para tentar novamente.");}
   String amount=String.format(Locale.US,"%.1f MB",bytes/1048576d)+(total>0?String.format(Locale.US," / %.1f MB",total/1048576d):"");
   report((state==DownloadManager.STATUS_PAUSED?"Aguardando conexão: ":"Baixando: ")+amount,total>0?(int)Math.min(100,bytes*100/total):-1);
   handler.postDelayed(poll,1500);
  }catch(Exception e){fail(e);}
 }
 private void prepareRender(){
  if(stopped||rendering)return;rendering=true;handler.removeCallbacks(poll);report("Preparando capa e trecho…",-1);
  try{foreground(true);}catch(Exception e){fail(e);return;}
  io.execute(()->{try{
   File source=sourceFile!=null?sourceFile:Catalog.original(this,game);long duration;
   try(MediaMetadataRetriever mmr=new MediaMetadataRetriever()){mmr.setDataSource(source.getAbsolutePath());duration=Long.parseLong(mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION));}
   if(duration<65000)throw new IOException("Gameplay menor que 65 segundos.");
   long previous=prefs.getLong("last:"+game.id(),-1),start=prefs.getLong("clip:"+game.id(),-1);
   if(start<0||start+65000>duration){long lo=duration>245000?75000:0,hi=Math.max(lo,duration-65000-(duration>245000?100000:0));Random r=new Random();for(int i=0;i<12;i++){start=lo+(long)(r.nextDouble()*(hi-lo));if(Math.abs(start-previous)>=65000||hi-lo<130000)break;}}
   prefs.edit().putLong("clip:"+game.id(),start).apply();
   Bitmap art=cover(game);
   Bitmap layout=layout(game,art,OwnLibrary.credit(this,game));
   long chosen=start;boolean software=requiresSoftware(source);handler.post(()->{if(!stopped){if(software)exportSoftware(source,chosen,layout);else export(source,chosen,layout);}});
  }catch(Exception e){handler.post(()->fail(e));}});
 }
 private byte[] readUrl(String url,int max)throws IOException{
  HttpURLConnection c=(HttpURLConnection)new URL(url).openConnection();c.setConnectTimeout(20000);c.setReadTimeout(20000);c.setInstanceFollowRedirects(true);c.setRequestProperty("User-Agent","BenedictShorts/0.1 (gameplay editing app)");
  try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] buf=new byte[8192];int n;while((n=in.read(buf))!=-1){if(out.size()+n>max)throw new IOException("Resposta muito grande.");out.write(buf,0,n);}return out.toByteArray();}finally{c.disconnect();}
 }
 private Bitmap cover(Catalog.Game g)throws Exception{
  File saved=new File(getFilesDir(),g.id()+"-cover.png");if(saved.exists()){Bitmap b=BitmapFactory.decodeFile(saved.toString());if(b!=null)return b;}
  String url=g.cover();
  if(url.isEmpty()){
   String api="https://en.wikipedia.org/w/api.php?action=query&prop=pageimages&piprop=original&pilicense=any&format=json&titles="+URLEncoder.encode(g.wiki(),"UTF-8");
   JSONObject pages=new JSONObject(new String(readUrl(api,2*1024*1024),StandardCharsets.UTF_8)).getJSONObject("query").getJSONObject("pages");
   url=pages.getJSONObject(pages.keys().next()).getJSONObject("original").getString("source");
  }
  byte[] bytes=readUrl(url,15*1024*1024);Bitmap b=BitmapFactory.decodeByteArray(bytes,0,bytes.length);if(b==null)throw new IOException("Capa indisponível.");try(FileOutputStream o=new FileOutputStream(saved)){b.compress(Bitmap.CompressFormat.PNG,100,o);}return b;
 }
 static Bitmap layout(Catalog.Game g,Bitmap cover,String credit){
  Bitmap b=Bitmap.createBitmap(1080,1920,Bitmap.Config.ARGB_8888);Canvas c=new Canvas(b);Paint p=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
  p.setShader(new LinearGradient(0,0,0,1920,0xff5b5959,0xff101010,Shader.TileMode.CLAMP));c.drawRect(0,0,1080,1920,p);p.setShader(null);
  p.setXfermode(new PorterDuffXfermode(PorterDuff.Mode.CLEAR));c.drawRect(0,492,1080,1100,p);p.setXfermode(null);
  p.setColor(Color.WHITE);p.setTypeface(Typeface.create("sans-serif-condensed",Typeface.BOLD));p.setTextAlign(Paint.Align.CENTER);
  String name=g.name().toUpperCase(Locale.ROOT);float size=118;String[] lines={name};while(size>40){p.setTextSize(size);if(p.measureText(name)<=940){lines=new String[]{name};break;}int split=name.lastIndexOf(' ',name.length()/2);if(split<1)split=name.indexOf(' ');if(split>0){String first=name.substring(0,split),second=name.substring(split+1);if(Math.max(p.measureText(first),p.measureText(second))<=940){lines=new String[]{first,second};break;}}size-=4;}
  p.setTextSize(size);for(int i=0;i<lines.length;i++)centerText(c,p,lines[i],540,300+(i-(lines.length-1)/2f)*145);
  float scale=Math.min(324f/cover.getWidth(),458f/cover.getHeight());c.drawBitmap(cover,null,new RectF(60,1128,60+cover.getWidth()*scale,1128+cover.getHeight()*scale),p);
  p.setTypeface(Typeface.create("sans-serif",Typeface.NORMAL));p.setTextAlign(Paint.Align.LEFT);
  String[] info={"Release: "+g.year(),"Publisher: "+g.publisher(),"Developer: "+g.developer(),"Platform: "+g.platform()};for(int i=0;i<info.length;i++){p.setTextSize(49);while(p.measureText(info[i])>555&&p.getTextSize()>24)p.setTextSize(p.getTextSize()-1);centerText(c,p,info[i],410,1155+i*110);}
  p.setTextAlign(Paint.Align.CENTER);p.setTextSize(27);p.setColor(0xffd8d8d8);centerText(c,p,credit,540,1610);return b;
 }
 private static void centerText(Canvas c,Paint p,String s,float x,float y){c.drawText(s,x,y-(p.ascent()+p.descent())/2,p);}
 private void export(File source,long start,Bitmap layout){
  try{
   File out=Catalog.temp(this,game);if(out.exists()&&!out.delete())throw new IOException("Não foi possível limpar renderização anterior.");
   MediaItem item=new MediaItem.Builder().setUri(Uri.fromFile(source)).setClippingConfiguration(new MediaItem.ClippingConfiguration.Builder().setStartPositionMs(start).setEndPositionMs(start+65000).build()).build();
   MatrixTransformation move=timeUs->{Matrix m=new Matrix();m.setTranslate(0f,2f*(960f-796f)/1920f);return m;};
   List<Effect> video=Arrays.asList(Presentation.createForWidthAndHeight(1080,608,Presentation.LAYOUT_SCALE_TO_FIT),Presentation.createForWidthAndHeight(1080,1920,Presentation.LAYOUT_SCALE_TO_FIT),move,new OverlayEffect(Collections.singletonList(BitmapOverlay.createStaticBitmapOverlay(layout))));
   EditedMediaItem edited=new EditedMediaItem.Builder(item).setEffects(new Effects(Collections.emptyList(),video)).build();
   transformer=new Transformer.Builder(this).setAssetLoaderFactory(new DefaultAssetLoaderFactory(this,new DefaultDecoderFactory.Builder(this).setEnableDecoderFallback(true).build(),Clock.DEFAULT)).setVideoMimeType(MimeTypes.VIDEO_H264).setAudioMimeType(MimeTypes.AUDIO_AAC).addListener(new Transformer.Listener(){
    @Override public void onCompleted(Composition composition,ExportResult result){handler.removeCallbacks(renderPoll);report("Salvando na galeria…",-1);io.execute(()->saveGallery(out,start));}
    @Override public void onError(Composition composition,ExportResult result,ExportException error){handler.removeCallbacks(renderPoll);transformer=null;android.util.Log.w("BenedictShorts","Hardware render failed; switching to software",error);if(!stopped)exportSoftware(source,start,layout);}
   }).build();
   transformer.start(edited,out.getAbsolutePath());handler.post(renderPoll);
  }catch(Exception e){handler.removeCallbacks(renderPoll);if(transformer!=null)try{transformer.cancel();}catch(Exception ignored){}transformer=null;android.util.Log.w("BenedictShorts","Hardware render unavailable",e);if(!stopped)exportSoftware(source,start,layout);}
 }
 private boolean requiresSoftware(File file){
  MediaExtractor extractor=new MediaExtractor();
  try{
   extractor.setDataSource(file.getAbsolutePath());
   for(int i=0;i<extractor.getTrackCount();i++){
    MediaFormat format=extractor.getTrackFormat(i);
    if(!"video/avc".equals(format.getString(MediaFormat.KEY_MIME)))continue;
    if(format.containsKey(MediaFormat.KEY_PROFILE)){
     int p=format.getInteger(MediaFormat.KEY_PROFILE);
     if(p==16||p==32||p==64)return true; // AVC High 10/422/444.
    }
    java.nio.ByteBuffer csd=format.getByteBuffer("csd-0");
    if(csd!=null){java.nio.ByteBuffer b=csd.duplicate();for(int j=b.position();j+4<b.limit();j++){if(b.get(j)==0&&b.get(j+1)==0&&b.get(j+2)==1&&(b.get(j+3)&31)==7){int p=b.get(j+4)&255;if(p==110||p==122||p==244)return true;}}}
   }
  }catch(Exception e){android.util.Log.w("BenedictShorts","Profile probe unavailable",e);}finally{extractor.release();}
  return false;
 }
 private void exportSoftware(File source,long start,Bitmap layout){
  if(stopped||softwareStarted)return;
  softwareStarted=true;
  handler.removeCallbacks(renderPoll);report("Renderizando em modo compatível…",0);
  io.execute(()->{
   File overlay=new File(getCacheDir(),game.id()+"-overlay.png"),out=Catalog.temp(this,game);
   try{
    File binary=new File(getApplicationInfo().nativeLibraryDir,"libbenedict_ffmpeg.so");
    if(!binary.isFile())throw new IOException("Renderizador compatível não está instalado.");
    if(out.exists()&&!out.delete())throw new IOException("Não foi possível limpar a renderização anterior.");
    try(FileOutputStream os=new FileOutputStream(overlay)){if(!layout.compress(Bitmap.CompressFormat.PNG,100,os))throw new IOException("Não foi possível preparar o layout.");}
    String filter="[0:v]scale=1080:608:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,pad=1080:608:(ow-iw)/2:(oh-ih)/2:black,pad=1080:1920:0:492:black[game];[game][1:v]overlay=0:0:format=yuv420:repeatlast=1,format=yuv420p[out]";
    List<String> args=new ArrayList<>(Arrays.asList(binary.getAbsolutePath(),"-hide_banner","-nostdin","-loglevel","warning","-y","-ss",String.format(Locale.US,"%.3f",start/1000d),"-threads","4","-i",source.getAbsolutePath(),"-i",overlay.getAbsolutePath(),"-filter_complex_threads","2","-filter_complex",filter,"-map","[out]","-map","0:a:0?","-t","65","-c:v","libx264","-preset","ultrafast","-crf","20","-threads","4","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart","-progress","pipe:1","-nostats",out.getAbsolutePath()));
    java.lang.Process p=new ProcessBuilder(args).redirectErrorStream(true).start();softwareProcess=p;String last="";
    try(BufferedReader br=new BufferedReader(new InputStreamReader(p.getInputStream(),StandardCharsets.UTF_8))){String line;while((line=br.readLine())!=null){if(stopped){p.destroy();return;}if(line.startsWith("out_time_us=")){try{int n=(int)Math.max(0,Math.min(99,Long.parseLong(line.substring(12))*100/65000000L));handler.post(()->report("Renderizando em modo compatível: "+n+"%",n));}catch(NumberFormatException ignored){}}else if(!line.contains("=")){last=line;android.util.Log.d("BenedictFFmpeg",line);}}}
    int result=p.waitFor();softwareProcess=null;
    if(stopped)return;
    if(result!=0||!out.isFile()||out.length()<100000)throw new IOException("Conversão de vídeo falhou ("+result+"). "+last);
    handler.post(()->report("Salvando na galeria…",-1));saveGallery(out,start);
   }catch(Exception e){if(!stopped)handler.post(()->fail(e));}finally{softwareProcess=null;overlay.delete();}
  });
 }
 private void saveGallery(File out,long start){
  Uri uri=null;try{
   try(MediaMetadataRetriever mmr=new MediaMetadataRetriever()){mmr.setDataSource(out.getAbsolutePath());long d=Long.parseLong(mmr.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION));if(d<64000||d>67000)throw new IOException("Duração exportada inválida: "+d+" ms.");}
   ContentValues v=new ContentValues();v.put(MediaStore.Video.Media.DISPLAY_NAME,game.id()+"-short-"+System.currentTimeMillis()+".mp4");v.put(MediaStore.Video.Media.MIME_TYPE,"video/mp4");v.put(MediaStore.Video.Media.RELATIVE_PATH,"Movies/Benedict Shorts");v.put(MediaStore.Video.Media.IS_PENDING,1);
   ContentResolver cr=getContentResolver();uri=cr.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,v);if(uri==null)throw new IOException("Não foi possível salvar na galeria.");
   try(InputStream in=new FileInputStream(out);OutputStream dest=cr.openOutputStream(uri)){if(dest==null)throw new IOException("Galeria indisponível.");byte[] buf=new byte[1024*1024];int n;while((n=in.read(buf))!=-1)dest.write(buf,0,n);}
   v.clear();v.put(MediaStore.Video.Media.IS_PENDING,0);cr.update(uri,v,null,null);
   String old=prefs.getString("short:"+game.id(),"");String all=prefs.getString("shorts:"+game.id(),"");String state=prefs.getString("state:"+game.id(),"");
   prefs.edit().putString("short:"+game.id(),uri.toString()).putString("shorts:"+game.id(),all+(all.isEmpty()?"":"\n")+uri).putString("state:"+game.id(),state.equals("published")?state:"generated").putLong("last:"+game.id(),start).remove("clip:"+game.id()).remove("job").apply();
   out.delete();handler.post(()->finish("Short salvo na galeria."));
  }catch(Exception e){if(uri!=null)try{getContentResolver().delete(uri,null,null);}catch(Exception ignored){}handler.post(()->fail(e));}
 }
 private void fail(Exception e){android.util.Log.e("BenedictShorts","Production error",e);String m=e.getMessage()==null?e.getClass().getSimpleName():e.getMessage();if(m.length()>180)m=m.substring(0,177)+"…";finish("Erro: "+m);}
 private void finish(String s){if(stopped)return;prefs.edit().putString("status",s).putInt("progress",-1).apply();stopped=true;running=false;stopForeground(STOP_FOREGROUND_REMOVE);stopSelf();}
 @Override public void onDestroy(){stopped=true;running=false;handler.removeCallbacksAndMessages(null);if(transformer!=null)try{transformer.cancel();}catch(Exception ignored){}if(softwareProcess!=null)softwareProcess.destroy();io.shutdownNow();if(wake!=null&&wake.isHeld())wake.release();super.onDestroy();}
}
