package com.benedict.shorts;

import android.app.job.*;
import android.content.*;
import android.net.Uri;
import android.provider.MediaStore;
import android.database.Cursor;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.*;
import org.json.*;

public final class SyncJob extends JobService {
    static final String BASE="http://100.110.0.31:8765";
    private static final String FOLDER="Movies/Benedict Shorts/";
    static final ExecutorService worker=Executors.newSingleThreadExecutor();
    static SharedPreferences prefs(Context c){return c.getSharedPreferences("gallery",MODE_PRIVATE);}
    static void schedule(Context c){
        JobScheduler jobs=c.getSystemService(JobScheduler.class);
        if(jobs.getPendingJob(506)==null){
            JobInfo info=new JobInfo.Builder(506,new ComponentName(c,SyncJob.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true)
                .setPeriodic(15*60*1000L).build();
            if(jobs.schedule(info)!=JobScheduler.RESULT_SUCCESS)throw new IllegalStateException();
        }
    }
    private Future<?> task;
    @Override public boolean onStartJob(JobParameters params){
        task=worker.submit(()->{
            boolean ok=sync(this);
            if(!Thread.currentThread().isInterrupted())jobFinished(params,!ok);
        });
        return true;
    }
    @Override public boolean onStopJob(JobParameters params){
        if(task!=null)task.cancel(true);
        return true;
    }
    static HttpURLConnection open(String path,String token)throws IOException{
        HttpURLConnection h=(HttpURLConnection)new URL(BASE+path).openConnection();
        h.setConnectTimeout(12000);h.setReadTimeout(45000);
        h.setInstanceFollowRedirects(false);h.setUseCaches(false);
        h.setRequestProperty("X-Sync-Key",token);
        if(h.getResponseCode()!=200){h.disconnect();throw new IOException();}
        return h;
    }
    static JSONObject json(String path,String token)throws Exception{
        HttpURLConnection h=open(path,token);
        try(BufferedReader reader=new BufferedReader(new InputStreamReader(h.getInputStream(),StandardCharsets.UTF_8))){
            StringBuilder s=new StringBuilder();
            String line;while((line=reader.readLine())!=null)s.append(line);
            return new JSONObject(s.toString());
        }finally{h.disconnect();}
    }
    private static boolean owned(ContentResolver r,JSONObject old)throws Exception{
        if(old==null)return false;
        Uri uri=Uri.parse(old.getString("uri"));
        try(Cursor cur=r.query(uri,new String[]{"relative_path","_display_name","owner_package_name","_size"},null,null,null)){
            return cur!=null&&cur.moveToFirst()&&FOLDER.equals(cur.getString(0))
                &&old.getString("name").equals(cur.getString(1))
                &&"com.benedict.shorts".equals(cur.getString(2))
                &&old.getLong("size")==cur.getLong(3);
        }
    }
    static void remove(ContentResolver r,JSONObject old)throws Exception{
        if(owned(r,old)&&r.delete(Uri.parse(old.getString("uri")),null,null)!=1)throw new IOException();
    }
    static JSONObject download(ContentResolver r,String id,JSONObject item)throws Exception{
        String name=item.getString("name"),sha=item.getString("sha");
        if(!name.endsWith(".mp4")||name.contains("/")||name.contains("\\")||!id.matches("[a-z0-9]+"))throw new IOException();
        HttpURLConnection h=open("/sync/file/"+id+"/"+sha,activeKey);
        Uri uri=null;
        boolean success=false;
        try{
            ContentValues v=new ContentValues();
            v.put("_display_name",name);v.put("mime_type","video/mp4");
            v.put("relative_path",FOLDER);v.put("is_pending",1);
            uri=r.insert(MediaStore.Video.Media.EXTERNAL_CONTENT_URI,v);
            if(uri==null)throw new IOException();
            MessageDigest digest=MessageDigest.getInstance("SHA-256");
            long length=0;
            try(InputStream in=h.getInputStream();OutputStream out=r.openOutputStream(uri,"w")){
                byte[] buf=new byte[131072];int n;
                while((n=in.read(buf))!=-1){
                    if(Thread.currentThread().isInterrupted())throw new InterruptedIOException();
                    digest.update(buf,0,n);out.write(buf,0,n);length+=n;
                }
            }
            String hash=String.format(Locale.ROOT,"%064x",new java.math.BigInteger(1,digest.digest()));
            if(!sha.equals(hash)||length!=item.getLong("size"))throw new IOException();
            v.clear();v.put("is_pending",0);
            if(r.update(uri,v,null,null)!=1)throw new IOException();
            try(Cursor cur=r.query(uri,new String[]{"_display_name"},null,null,null)){
                if(cur==null||!cur.moveToFirst())throw new IOException();
                JSONObject record=new JSONObject().put("uri",uri.toString()).put("name",cur.getString(0))
                    .put("sha",sha).put("size",length);
                success=true;
                return record;
            }
        }finally{
            h.disconnect();
            if(!success&&uri!=null)r.delete(uri,null,null);
        }
    }
    private static String activeKey;
    static boolean sync(Context c){
        SharedPreferences p=prefs(c);
        ContentResolver r=c.getContentResolver();
        try{
            activeKey=p.getString("token","");
            if(activeKey.isEmpty())return false;
            JSONObject data=json("/sync/list",activeKey);
            JSONArray deleted=data.getJSONArray("removed"),items=data.getJSONArray("files");
            for(int i=0;i<deleted.length();i++){
                String k="file:"+deleted.getString(i);
                if(p.contains(k)){
                    remove(r,new JSONObject(p.getString(k,"{}")));
                    p.edit().remove(k).commit();
                }
            }
            int count=0;
            for(int i=0;i<items.length();i++){
                JSONObject item=items.getJSONObject(i);
                String id=item.getString("id"),k="file:"+id;
                JSONObject old=p.contains(k)?new JSONObject(p.getString(k,"{}")):null;
                if(!owned(r,old)||!item.getString("sha").equals(old.getString("sha"))){
                    JSONObject record=download(r,id,item);
                    if(!p.edit().putString(k,record.toString()).commit())throw new IOException();
                    remove(r,old);
                }
                count++;
            }
            String now=new java.text.SimpleDateFormat("dd/MM HH:mm",Locale.getDefault()).format(new Date());
            p.edit().putString("status","Sincronizado em "+now+" • "+count+" vídeo(s)").apply();
            return true;
        }catch(Exception e){
            p.edit().putString("status","Sincronização pendente. Confira o Tailscale e o notebook.").apply();
            return false;
        }
    }
}
