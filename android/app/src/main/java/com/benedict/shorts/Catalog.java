package com.benedict.shorts;
import android.content.*;
import android.os.Environment;
import java.io.File;
import java.util.*;
final class Catalog {
 static final Game[] GAMES={
  new Game("snes-cool-world","Cool World","Super Nintendo","1992","Ocean Software","Painting by Numbers","MadMatty","SNES","https://archive.org/download/snes-longplay-cool-world-us/SNES_Longplay_-_Cool_World_-_US.mp4","https://raw.githubusercontent.com/libretro-thumbnails/Nintendo_-_Super_Nintendo_Entertainment_System/master/Named_Boxarts/Cool%20World%20(USA).png","Cool World (video game)"),
  new Game("ps2-airblade","AirBlade","PlayStation 2","2002","Namco Hometek","Criterion Games","Spazbo4","PS2","https://archive.org/download/PS2_Longplay_Airblade/PS2_Longplay_Airblade.mp4","","AirBlade")
 };
 record Game(String id,String name,String platform,String year,String publisher,String developer,String author,String tag,String url,String cover,String wiki){
  String caption(){return name+" - "+platform+" - "+year+"\n\n#"+tag+" #Gameplay\n\nCredits: World of Longplays / "+author+"\nhttps://longplays.org/";}
 }
 static Game get(String id){for(Game g:GAMES)if(g.id().equals(id))return g;return null;}
 static SharedPreferences prefs(Context c){return c.getSharedPreferences("benedict",Context.MODE_PRIVATE);}
 static File original(Context c,Game g){return new File(c.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS),g.id()+".mp4");}
 static File temp(Context c,Game g){return new File(c.getCacheDir(),g.id()+"-render.mp4");}
 static Game next(Context c){List<Game> pool=new ArrayList<>();for(Game g:GAMES)if(prefs(c).getString("state:"+g.id(),"").isEmpty())pool.add(g);return pool.isEmpty()?null:pool.get(new Random().nextInt(pool.size()));}
}
