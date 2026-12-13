package com.benedict.shorts;

import android.Manifest;
import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.*;
import android.view.*;
import android.widget.*;
import androidx.media3.common.util.UnstableApi;
import java.io.File;
import java.util.*;

@UnstableApi
public class MainActivity extends Activity {
 private final Handler handler=new Handler(Looper.getMainLooper());
 private SharedPreferences prefs;
 private AppUpdater updater;
 private TextView title,meta,status,caption;
 private Button generate,change,lists,copy,deleteOriginal,deleteShort,play;
 private LinearLayout options;
 private Catalog.Game current;
 private boolean manual=false,starting=false;
 private int dark=0xff111315,card=0xff1b1e23,secondary=0xff2a2d34,muted=0xffb6bac2;
 private final Runnable tick=new Runnable(){public void run(){refresh();handler.postDelayed(this,1000);}};
 int dp(float d){return Math.round(d*getResources().getDisplayMetrics().density);}
 @Override public void onCreate(Bundle state){
  super.onCreate(state);prefs=Catalog.prefs(this);
  getWindow().setStatusBarColor(dark);getWindow().setNavigationBarColor(dark);
  ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);scroll.setBackgroundColor(dark);
  LinearLayout root=new LinearLayout(this);root.setOrientation(LinearLayout.VERTICAL);root.setPadding(dp(16),dp(16),dp(16),dp(24));scroll.addView(root);
  scroll.setOnApplyWindowInsetsListener((view,insets)->{if(Build.VERSION.SDK_INT>=30){android.graphics.Insets bars=insets.getInsets(WindowInsets.Type.systemBars());view.setPadding(bars.left,bars.top,bars.right,bars.bottom);}return insets;});
  LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);root.addView(header);
  TextView brand=text("BENEDICT SHORTS",21,Color.WHITE,true);header.addView(brand,new LinearLayout.LayoutParams(0,dp(42),1));header.addView(text("0.4 native",11,muted,false));
  LinearLayout body=new LinearLayout(this);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(16),dp(16),dp(16),dp(16));body.setBackground(bg(card,14,0xff373a40));root.addView(body,new LinearLayout.LayoutParams(-1,-2));
  title=text("Pronto para sortear",23,Color.WHITE,true);body.addView(title);
  meta=text("Ordem aleatória · todas as plataformas",14,muted,false);body.addView(meta);
  generate=button(body,"Gerar Shorts",true,()->start(false));change=button(body,"Trocar trecho",false,()->start(true));lists=button(body,"Listas",false,this::showList);
  status=text("Pronto para gerar.",14,muted,false);status.setPadding(0,dp(12),0,dp(10));body.addView(status);
  View line=new View(this);line.setBackgroundColor(0xff373a40);body.addView(line,new LinearLayout.LayoutParams(-1,dp(1)));
  TextView label=text("TEXTO PARA PUBLICAÇÃO",12,muted,true);label.setPadding(0,dp(14),0,dp(8));body.addView(label);
  caption=text("O texto será preenchido após a escolha do jogo.",14,Color.WHITE,false);caption.setTextIsSelectable(true);caption.setPadding(dp(12),dp(12),dp(12),dp(12));caption.setBackground(bg(dark,8,0xff454952));caption.setMinHeight(dp(112));body.addView(caption,new LinearLayout.LayoutParams(-1,-2));
  copy=button(body,"Copiar",false,()->{if(current!=null){((ClipboardManager)getSystemService(CLIPBOARD_SERVICE)).setPrimaryClip(ClipData.newPlainText("Benedict Shorts",OwnLibrary.caption(this,current)));Toast.makeText(this,"Copiado",Toast.LENGTH_SHORT).show();}});
  LinearLayout row=new LinearLayout(this);row.setOrientation(LinearLayout.HORIZONTAL);body.addView(row);
  deleteOriginal=smallButton(row,"Excluir arquivo original",()->confirmDelete(true));deleteShort=smallButton(row,"Excluir Shorts",()->confirmDelete(false));
  play=button(body,"Abrir Short salvo",false,this::openShort);play.setVisibility(View.GONE);
  Button settings=button(root,"Opções e permissões",false,()->options.setVisibility(options.getVisibility()==View.VISIBLE?View.GONE:View.VISIBLE));
  options=new LinearLayout(this);options.setOrientation(LinearLayout.VERTICAL);options.setPadding(dp(12),dp(8),dp(12),dp(8));options.setBackground(bg(card,10,0xff373a40));root.addView(options,new LinearLayout.LayoutParams(-1,-2));options.setVisibility(View.GONE);
  options.addView(text("Os gameplays ficam na pasta privada do app. Os Shorts são salvos na galeria. Não é preciso autorizar uma pasta.",13,muted,false));
  button(options,"Notificações",false,()->{if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},42);else Toast.makeText(this,"Notificações já autorizadas.",Toast.LENGTH_SHORT).show();});
  button(options,"Configurações de bateria",false,()->{try{startActivity(new Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+getPackageName())));}catch(Exception e){Toast.makeText(this,"Abra Configurações > Aplicativos.",Toast.LENGTH_SHORT).show();}});
  button(options,"Autorizar biblioteca de gameplays próprios",false,()->pickOwn(true));
  button(options,"Associar gameplay próprio ao jogo",false,()->pickOwn(false));
  button(options,"Desvincular biblioteca / gameplay próprio",false,this::unlinkOwn);
  button(options,"Baixar meus vídeos no YouTube Studio",false,()->openSite("https://studio.youtube.com/"));
  button(options,"Exportar meus vídeos no Google Takeout",false,()->openSite("https://takeout.google.com/"));
  options.addView(text("Na pasta autorizada, nomeie os arquivos como Jogo - Plataforma.mp4. Se houver mais de um candidato, associe o arquivo ao jogo manualmente.",13,muted,false));
  updater=new AppUpdater(this);
  button(options,"Verificar atualização",false,()->updater.checkNow());
  setContentView(scroll);
  current=Catalog.get(prefs.getString("selected",""));refresh();
  if(Build.VERSION.SDK_INT>=33&&checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED&&!prefs.getBoolean("asked-notifications",false)){prefs.edit().putBoolean("asked-notifications",true).apply();requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS},42);}
 }
 private GradientDrawable bg(int color,int radius,int stroke){GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));if(stroke!=0)d.setStroke(dp(1),stroke);return d;}
 private TextView text(String value,int size,int color,boolean bold){TextView t=new TextView(this);t.setText(value);t.setTextSize(size);t.setTextColor(color);if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);return t;}
 private Button makeButton(String name,boolean primary,Runnable action){Button b=new Button(this);b.setAllCaps(false);b.setText(name);b.setTextSize(15);b.setTypeface(Typeface.DEFAULT,Typeface.BOLD);b.setTextColor(primary?dark:Color.WHITE);b.setBackground(bg(primary?0xffe9ecf1:secondary,10,primary?0xffe9ecf1:0xff474b53));b.setPadding(dp(10),dp(10),dp(10),dp(10));b.setOnClickListener(v->action.run());return b;}
 private Button button(LinearLayout layout,String name,boolean primary,Runnable action){Button b=makeButton(name,primary,action);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,dp(primary?55:48));lp.topMargin=dp(10);layout.addView(b,lp);return b;}
 private Button smallButton(LinearLayout layout,String name,Runnable action){Button b=makeButton(name,false,action);b.setTextSize(12);LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,dp(52),1);lp.topMargin=dp(10);lp.setMargins(dp(2),dp(10),dp(2),0);layout.addView(b,lp);return b;}
 private void enabled(Button b,boolean value){b.setEnabled(value);b.setAlpha(value?1f:.4f);}
 private void refresh(){
  boolean working=ProductionService.running||starting;
  Catalog.Game active=Catalog.get(prefs.getString("job",""));if(working&&active!=null)current=active;
  if(current!=null){title.setText(current.name());meta.setText(current.platform()+" · "+current.year()+" · "+OwnLibrary.credit(this,current));caption.setText(OwnLibrary.caption(this,current));}
  status.setText(prefs.getString("status","Pronto para gerar."));generate.setText(working?"Processando…":"Gerar Shorts");
  enabled(generate,!working);enabled(lists,!working);enabled(copy,current!=null);enabled(change,!working&&current!=null&&(prefs.getBoolean("ready:"+current.id(),false)||OwnLibrary.copy(this,current).isFile()));enabled(deleteOriginal,!working&&current!=null);enabled(deleteShort,!working&&current!=null);
  boolean has=current!=null&&!prefs.getString("short:"+current.id(),"").isEmpty();play.setVisibility(has?View.VISIBLE:View.GONE);enabled(play,has&&!working);
 }
 private void start(boolean alternate){
  if(ProductionService.running||starting)return;
  Catalog.Game g=alternate?current:manual?current:Catalog.get(prefs.getString("job",""));
  if(g==null)g=Catalog.next(this);
  if(g==null){Toast.makeText(this,"Nenhum jogo pendente no catálogo piloto.",Toast.LENGTH_SHORT).show();return;}
  current=g;manual=false;starting=true;
  prefs.edit().putString("job",g.id()).putString("selected",g.id()).putString("status","Iniciando…").apply();refresh();
  Intent i=new Intent(this,ProductionService.class).putExtra("game",g.id()).putExtra("alternate",alternate);
  try{startForegroundService(i);}catch(Exception e){prefs.edit().putString("status","Não foi possível iniciar: "+e.getMessage()).apply();}
  handler.postDelayed(()->{starting=false;refresh();},1200);
 }
 private void showList(){
  if(ProductionService.running||starting)return;
  String[] rows=new String[Catalog.GAMES.length];for(int i=0;i<rows.length;i++){Catalog.Game g=Catalog.GAMES[i];String s=prefs.getString("state:"+g.id(),"");rows[i]=g.name()+" · "+g.platform()+"\n"+(s.equals("published")?"Publicado":s.equals("generated")?"Gerado":"Pendente");}
  new AlertDialog.Builder(this).setTitle("Listas · catálogo piloto").setItems(rows,(d,n)->{Catalog.Game g=Catalog.GAMES[n];new AlertDialog.Builder(this).setTitle(g.name()).setItems(new String[]{"Selecionar","Marcar como publicado","Voltar a pendente"},(dd,k)->{if(k==0){current=g;manual=true;prefs.edit().putString("selected",g.id()).remove("job").putString("status","Jogo selecionado.").apply();}else if(k==1)prefs.edit().putString("state:"+g.id(),"published").apply();else prefs.edit().remove("state:"+g.id()).apply();refresh();}).show();}).setNegativeButton("Fechar",null).show();
 }
 private void confirmDelete(boolean original){
  if(current==null||ProductionService.running||starting)return;Catalog.Game g=current;
  new AlertDialog.Builder(this).setTitle(original?"Excluir gameplay original?":"Excluir Shorts deste jogo?").setMessage("A checklist será preservada.").setNegativeButton("Cancelar",null).setPositiveButton("Excluir",(d,w)->{
   try{
    if(original){long id=prefs.getLong("download:"+g.id(),-1);if(id>=0)((DownloadManager)getSystemService(DOWNLOAD_SERVICE)).remove(id);File f=Catalog.original(this,g);if(f.exists()&&!f.delete())throw new Exception("Não foi possível excluir o arquivo.");File own=OwnLibrary.copy(this,g);if(own.exists()&&!own.delete())throw new Exception("Não foi possível excluir a cópia privada.");SharedPreferences.Editor e=prefs.edit().remove("download:"+g.id()).remove("ready:"+g.id()).remove("clip:"+g.id()).remove("own-copied:"+g.id());if(g.id().equals(prefs.getString("job","")))e.remove("job");e.putString("status","Gameplay original excluído.").apply();}
    else{String all=prefs.getString("shorts:"+g.id(),prefs.getString("short:"+g.id(),""));for(String uri:all.split("\n"))if(!uri.isEmpty())getContentResolver().delete(Uri.parse(uri),null,null);prefs.edit().remove("short:"+g.id()).remove("shorts:"+g.id()).putString("status","Shorts excluídos.").apply();}
   }catch(Exception e){prefs.edit().putString("status","Erro ao excluir: "+e.getMessage()).apply();}refresh();
  }).show();
 }
 private void openSite(String url){try{startActivity(new Intent(Intent.ACTION_VIEW,Uri.parse(url)));}catch(Exception e){Toast.makeText(this,"Não foi possível abrir o site.",Toast.LENGTH_SHORT).show();}}
 private void pickOwn(boolean folder){
  if(ProductionService.running||starting)return;
  if(!folder&&current==null){Toast.makeText(this,"Selecione um jogo em Listas.",Toast.LENGTH_SHORT).show();return;}
  if(!folder)prefs.edit().putString("own-picker-game",current.id()).apply();
  Intent i=new Intent(folder?Intent.ACTION_OPEN_DOCUMENT_TREE:Intent.ACTION_OPEN_DOCUMENT);
  if(!folder){i.setType("video/*");i.addCategory(Intent.CATEGORY_OPENABLE);}
  i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
  try{startActivityForResult(i,folder?81:82);}catch(Exception e){Toast.makeText(this,"Seletor de arquivos indisponível.",Toast.LENGTH_SHORT).show();}
 }
 @Override protected void onActivityResult(int request,int result,Intent data){
  super.onActivityResult(request,result,data);
  if((request!=81&&request!=82)||result!=RESULT_OK||data==null||data.getData()==null||ProductionService.running||starting)return;
  Uri uri=data.getData();
  try{
   getContentResolver().takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION);
   if(request==81){prefs.edit().putString("own-library",uri.toString()).putString("status","Biblioteca própria autorizada.").apply();}
   else{Catalog.Game g=Catalog.get(prefs.getString("own-picker-game",""));if(g==null)throw new Exception("Jogo não identificado.");current=g;manual=true;prefs.edit().putString("own-uri:"+g.id(),uri.toString()).putString("selected",g.id()).remove("clip:"+g.id()).remove("job").putString("status","Gameplay próprio associado. Toque em Gerar Shorts.").apply();}
  }catch(Exception e){prefs.edit().putString("status","Não foi possível autorizar a biblioteca: "+e.getMessage()).apply();}refresh();
 }
 private void unlinkOwn(){
  if(ProductionService.running||starting)return;
  new AlertDialog.Builder(this).setTitle("Desvincular fonte própria").setMessage("Nenhum arquivo pessoal será apagado.").setItems(new String[]{"Biblioteca inteira","Associação deste jogo"},(d,n)->{SharedPreferences.Editor e=prefs.edit();if(n==0)e.remove("own-library");else if(current!=null)e.remove("own-uri:"+current.id());e.putString("status","Fonte desvinculada.").apply();refresh();}).show();
 }
 private void openShort(){if(current==null)return;String u=prefs.getString("short:"+current.id(),"");if(u.isEmpty())return;try{startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(Uri.parse(u),"video/mp4").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));}catch(Exception e){Toast.makeText(this,"Abra a Galeria > Benedict Shorts.",Toast.LENGTH_SHORT).show();}}
 @Override protected void onResume(){super.onResume();handler.removeCallbacks(tick);handler.post(tick);if(updater!=null)updater.resume();}
 @Override protected void onPause(){handler.removeCallbacks(tick);if(updater!=null)updater.pause();super.onPause();}
 @Override protected void onDestroy(){if(updater!=null)updater.close();super.onDestroy();}
}
