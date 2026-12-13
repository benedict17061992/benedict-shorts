package com.benedict.shorts;

import android.app.*;
import android.content.*;
import android.content.pm.*;
import android.database.Cursor;
import android.net.Uri;
import android.os.*;
import android.provider.Settings;
import android.widget.Toast;
import androidx.core.content.FileProvider;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import org.json.JSONObject;

final class AppUpdater {
 private static final String ROOT="https://github.com/benedict17061992/benedict-shorts/releases/";
 private static final String JSON_URL=ROOT+"latest/download/update.json";
 private final MainActivity activity;
 private final SharedPreferences prefs;
 private final DownloadManager dm;
 private final Handler main=new Handler(Looper.getMainLooper());
 private final ExecutorService io=Executors.newSingleThreadExecutor();
 private boolean active,checking,closed,dialog,manual,permissionPrompted;
 private int prompted=-1;
 private long lastCheck=0;
 private final Runnable tick=new Runnable(){public void run(){if(active&&!closed){check(false);main.postDelayed(this,15000);}}};
 AppUpdater(MainActivity a){activity=a;prefs=a.getSharedPreferences("app-updates",Context.MODE_PRIVATE);dm=(DownloadManager)a.getSystemService(Context.DOWNLOAD_SERVICE);}
 void resume(){active=true;main.removeCallbacks(tick);main.post(tick);}
 void pause(){active=false;main.removeCallbacks(tick);}
 void close(){closed=true;pause();io.shutdownNow();}
 void checkNow(){check(true);}
 private void toast(String s){Toast.makeText(activity,s,Toast.LENGTH_LONG).show();}
 private File path(int version){File root=activity.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);if(root==null)throw new IllegalStateException("Armazenamento indisponível");return new File(new File(root,"updates"),"BenedictShorts-"+version+".apk");}
 private long installed()throws Exception{return activity.getPackageManager().getPackageInfo(activity.getPackageName(),0).getLongVersionCode();}
 private JSONObject manifest()throws Exception{
  HttpURLConnection c=(HttpURLConnection)new URL(JSON_URL).openConnection();
  c.setConnectTimeout(15000);c.setReadTimeout(15000);c.setUseCaches(false);c.setInstanceFollowRedirects(true);c.setRequestProperty("User-Agent","BenedictShorts-Android");
  try{if(c.getResponseCode()==404)return null;if(c.getResponseCode()!=200)throw new IOException("Servidor de atualização indisponível.");
   try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1){if(out.size()+n>65536)throw new IOException("Manifesto inválido.");out.write(buf,0,n);}return new JSONObject(out.toString(StandardCharsets.UTF_8.name()));}
  }finally{c.disconnect();}
 }
 private void check(boolean user){
  if(closed)return;if(user){manual=true;prompted=-1;permissionPrompted=false;}
  if(checking||!active||ProductionService.running)return;
  final boolean interactive=manual;manual=false;
  final long id=prefs.getLong("id",-1);
  if(id<0&&!interactive&&System.currentTimeMillis()-lastCheck<300000)return;
  checking=true;if(id<0)lastCheck=System.currentTimeMillis();
  io.execute(()->{try{
   long current=installed();
   if(id>=0){
    int version=prefs.getInt("version",0);if(version<=current){clear(true);return;}
    try(Cursor c=dm.query(new DownloadManager.Query().setFilterById(id))){
     if(c==null||!c.moveToFirst()){clear(true);return;}
     int state=c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
     if(state==DownloadManager.STATUS_FAILED){clear(true);if(interactive)main.post(()->toast("Download da atualização falhou. Tente novamente."));return;}
     if(state!=DownloadManager.STATUS_SUCCESSFUL){if(interactive)main.post(()->toast("Atualização baixando em segundo plano."));return;}
    }
    File apk=path(version);verify(apk,version,prefs.getString("sha",""));
    main.post(()->offer(apk,version));return;
   }
   JSONObject m=manifest();if(m==null||m.getLong("versionCode")<=current){if(interactive)main.post(()->toast("Nenhuma versão mais recente disponível."));return;}
   int version=m.getInt("versionCode");String url=m.getString("apkUrl"),hash=m.getString("sha256").toLowerCase(Locale.ROOT);
   if(!url.equals(ROOT+"download/android-v"+version+"/BenedictShorts.apk")||!hash.matches("[a-f0-9]{64}"))throw new IOException("Origem de atualização inválida.");
   File target=path(version);if(!target.getParentFile().exists()&&!target.getParentFile().mkdirs())throw new IOException("Não foi possível criar pasta de atualizações.");
   if(target.exists()&&!target.delete())throw new IOException("Não foi possível substituir atualização anterior.");
   DownloadManager.Request req=new DownloadManager.Request(Uri.parse(url)).setTitle("Benedict Shorts — atualização").setMimeType("application/vnd.android.package-archive").setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE).setAllowedOverMetered(true).setAllowedOverRoaming(false).setDestinationInExternalFilesDir(activity,Environment.DIRECTORY_DOWNLOADS,"updates/"+target.getName());
   long next=dm.enqueue(req);prefs.edit().putLong("id",next).putInt("version",version).putString("sha",hash).apply();main.post(()->toast("Nova versão baixando automaticamente."));
  }catch(Exception e){android.util.Log.w("BenedictUpdater","Update check",e);if(id>=0&&e instanceof SecurityException)clear(true);if(interactive||e instanceof SecurityException)main.post(()->toast("Atualização: "+e.getMessage()));}finally{main.post(()->checking=false);}});
 }
 private void clear(boolean remove){long id=prefs.getLong("id",-1);int v=prefs.getInt("version",0);if(remove&&id>=0)try{dm.remove(id);}catch(Exception ignored){}if(v>0)try{path(v).delete();}catch(Exception ignored){}prefs.edit().clear().apply();}
 private void verify(File apk,int version,String expected)throws Exception{
  if(!apk.isFile()||apk.length()<100000)throw new SecurityException("APK incompleto.");
  MessageDigest d=MessageDigest.getInstance("SHA-256");try(InputStream in=new FileInputStream(apk)){byte[] buf=new byte[65536];int n;while((n=in.read(buf))!=-1)d.update(buf,0,n);}
  StringBuilder hash=new StringBuilder();for(byte b:d.digest())hash.append(String.format(Locale.ROOT,"%02x",b&255));
  if(!hash.toString().equals(expected))throw new SecurityException("Arquivo não corresponde ao original publicado.");
  PackageManager pm=activity.getPackageManager();
  PackageInfo next=pm.getPackageArchiveInfo(apk.getAbsolutePath(),PackageManager.GET_SIGNING_CERTIFICATES),old=pm.getPackageInfo(activity.getPackageName(),PackageManager.GET_SIGNING_CERTIFICATES);
  if(next==null||!activity.getPackageName().equals(next.packageName)||next.getLongVersionCode()!=version||next.signingInfo==null||old.signingInfo==null||!new HashSet<>(Arrays.asList(next.signingInfo.getApkContentsSigners())).equals(new HashSet<>(Arrays.asList(old.signingInfo.getApkContentsSigners()))))throw new SecurityException("Assinatura da atualização não corresponde ao aplicativo instalado.");
 }
 private void offer(File apk,int version){
  if(closed||!active||ProductionService.running||dialog||prompted==version)return;
  prompted=version;dialog=true;
  new AlertDialog.Builder(activity).setTitle("Atualização disponível").setMessage("A nova versão já foi baixada. Instale por cima da atual para manter os vídeos e a checklist.").setNegativeButton("Depois",(d,w)->{}).setPositiveButton("Atualizar",(d,w)->install(apk)).setOnDismissListener(d->dialog=false).show();
 }
 private void install(File apk){
  try{
   if(!activity.getPackageManager().canRequestPackageInstalls()){
    permissionPrompted=true;prompted=-1;
    activity.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,Uri.parse("package:"+activity.getPackageName())));
    toast("Autorize a instalação pelo Benedict Shorts e volte ao app.");return;
   }
   Uri uri=FileProvider.getUriForFile(activity,activity.getPackageName()+".updates",apk);
   activity.startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri,"application/vnd.android.package-archive").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
  }catch(Exception e){toast("Não foi possível abrir o instalador: "+e.getMessage());}
 }
}
