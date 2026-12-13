package com.benedict.shorts;
import android.content.*;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.media.MediaMetadataRetriever;
import java.io.*;
import java.text.Normalizer;
import java.util.*;

final class OwnLibrary {
 static File copy(Context c,Catalog.Game g){return new File(Catalog.original(c,g).getParentFile(),g.id()+"-own.mp4");}
 static String norm(String s){return Normalizer.normalize(s,Normalizer.Form.NFD).replaceAll("\\p{M}","").toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9]+"," ").trim();}
 static boolean matches(Catalog.Game g,String filename){
  String lower=filename.toLowerCase(Locale.ROOT);
  if(!lower.endsWith(".mp4")&&!lower.endsWith(".mkv")&&!lower.endsWith(".mov")&&!lower.endsWith(".webm"))return false;
  String n=norm(filename.substring(0,filename.lastIndexOf('.'))),id=norm(g.id()),title=norm(g.name()),platform=norm(g.platform()),tag=norm(g.tag());
  // Exact ID, or explicit title and platform prefix; never match a title alone across platforms.
  return n.equals(id)||n.equals(title+" "+platform)||n.equals(title+" "+tag)||n.startsWith(title+" "+platform+" ")||n.startsWith(title+" "+tag+" ");
 }
 static Uri find(Context c,Catalog.Game g)throws Exception{
  SharedPreferences p=Catalog.prefs(c);String mapped=p.getString("own-uri:"+g.id(),"");
  if(!mapped.isEmpty())return Uri.parse(mapped);
  String folder=p.getString("own-library","");
  if(folder.isEmpty())return null;
  Uri tree=Uri.parse(folder);
  Uri children=DocumentsContract.buildChildDocumentsUriUsingTree(tree,DocumentsContract.getTreeDocumentId(tree));
  String[] cols={DocumentsContract.Document.COLUMN_DOCUMENT_ID,DocumentsContract.Document.COLUMN_DISPLAY_NAME,DocumentsContract.Document.COLUMN_MIME_TYPE};
  Uri match=null;
  try(Cursor cur=c.getContentResolver().query(children,cols,null,null,null)){
   if(cur==null)throw new IOException("Biblioteca própria indisponível.");
   while(cur.moveToNext()){
    String name=cur.getString(1),mime=cur.getString(2);
    if(name==null||DocumentsContract.Document.MIME_TYPE_DIR.equals(mime)||!matches(g,name))continue;
    if(match!=null)return null; // Ambiguous sources require explicit selection.
    match=DocumentsContract.buildDocumentUriUsingTree(tree,cur.getString(0));
   }
  }
  return match;
 }
 static void importCopy(Context c,Catalog.Game g,Uri uri)throws Exception{
  File target=copy(c,g),tmp=new File(target.getParentFile(),target.getName()+".part");
  if(tmp.exists())tmp.delete();
  try{
   try(InputStream in=c.getContentResolver().openInputStream(uri);OutputStream out=new FileOutputStream(tmp)){
    if(in==null)throw new IOException("Não foi possível abrir o gameplay próprio.");
    byte[] buf=new byte[1024*1024];int n;while((n=in.read(buf))!=-1){if(Thread.currentThread().isInterrupted())throw new InterruptedIOException();out.write(buf,0,n);}
   }
   if(tmp.length()<100000)throw new IOException("Arquivo próprio incompleto.");
   try(MediaMetadataRetriever retriever=new MediaMetadataRetriever()){
    retriever.setDataSource(tmp.getAbsolutePath());
    String duration=retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION);
    String width=retriever.extractMetadata(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH);
    if(duration==null||width==null||Long.parseLong(duration)<65000)throw new IOException("Selecione um vídeo válido com pelo menos 65 segundos.");
   }
   if(target.exists()&&!target.delete())throw new IOException("Não foi possível substituir a cópia privada.");
   if(!tmp.renameTo(target))throw new IOException("Não foi possível salvar a cópia privada.");
   Catalog.prefs(c).edit().putString("own-copied:"+g.id(),uri.toString()).apply();
  }finally{tmp.delete();}
 }
 static String credit(Context c,Catalog.Game g){return Catalog.prefs(c).getBoolean("source-own:"+g.id(),false)?"BenedictPlays":"World of Longplays / "+g.author();}
 static String caption(Context c,Catalog.Game g){
  return g.name()+" - "+g.platform()+" - "+g.year()+"\n\n#"+g.tag()+" #Gameplay\n\nCredits: "+credit(c,g)+(Catalog.prefs(c).getBoolean("source-own:"+g.id(),false)?"\nhttps://www.youtube.com/@BenedictPlays":"\nhttps://longplays.org/");
 }
}
