package com.benedict.shorts;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.os.*;
import android.text.InputType;
import android.view.View;
import android.widget.*;

public final class SyncActivity extends Activity {
    private final Handler ui=new Handler(Looper.getMainLooper());
    private TextView status;
    private EditText code;
    private Button pair,refresh;
    private boolean running=false;
    private final Runnable poll=new Runnable(){
        @Override public void run(){
            if(!running&&paired())start("");
            ui.postDelayed(this,15000);
        }
    };
    private boolean paired(){return SyncJob.prefs(this).contains("token");}
    private TextView label(LinearLayout root,String text,int size){
        TextView t=new TextView(this);
        t.setText(text);t.setTextSize(size);t.setTextColor(Color.WHITE);
        t.setPadding(0,18,0,18);root.addView(t);return t;
    }
    private Button button(LinearLayout root,String title){
        Button b=new Button(this);b.setText(title);b.setAllCaps(false);root.addView(b);return b;
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        ScrollView scroll=new ScrollView(this);
        scroll.setBackgroundColor(0xff101417);
        LinearLayout root=new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int d=(int)(getResources().getDisplayMetrics().density*24);
        root.setPadding(d,3*d,d,3*d);scroll.addView(root);setContentView(scroll);
        label(root,"Benedict Shorts",26).setTextColor(0xff96f1ca);
        label(root,"Galeria automática",20);
        label(root,"Mantenha o Tailscale conectado. Os vídeos vão para Movies/Benedict Shorts. Ao excluir um Short no painel, o app remove apenas a cópia que ele salvou.",15);
        status=label(root,SyncJob.prefs(this).getString("status","No Chrome, abra Sincronizar celular e gere o código."),16);
        code=new EditText(this);code.setHint("Código de 8 dígitos");
        code.setInputType(InputType.TYPE_CLASS_NUMBER);root.addView(code);
        pair=button(root,"Parear com o notebook");
        pair.setOnClickListener(v->{String pin=code.getText().toString().trim();if(pin.matches("[0-9]{8}"))start(pin);else code.setError("Use os 8 dígitos");});
        refresh=button(root,"Sincronizar agora");
        refresh.setOnClickListener(v->start(""));
        label(root,"Com esta tela aberta, a verificação ocorre a cada 15 segundos. Em segundo plano, o Android agenda a sincronização e pode adiá-la para poupar bateria.",14);
        button(root,"Novo pareamento").setOnClickListener(v->{code.setVisibility(View.VISIBLE);pair.setVisibility(View.VISIBLE);});
        button(root,"Abrir versão anterior").setOnClickListener(v->startActivity(new Intent(this,MainActivity.class)));
        update();
    }
    private void update(){
        code.setVisibility(paired()?View.GONE:View.VISIBLE);
        pair.setVisibility(code.getVisibility());
        refresh.setVisibility(paired()?View.VISIBLE:View.GONE);
    }
    private void start(String pin){
        if(running)return;
        running=true;
        status.setText("Verificando vídeos…");
        SyncJob.worker.execute(()->{
            String message;
            try{
                if(!pin.isEmpty()){
                    String key=SyncJob.json("/sync/pair",pin).getString("key");
                    SyncJob.prefs(this).edit().putString("token",key).commit();
                }
                SyncJob.schedule(this);
                SyncJob.sync(this);
                message=SyncJob.prefs(this).getString("status","");
            }catch(Exception ex){message="Confira o Tailscale e gere outro código no painel.";}
            final String result=message;
            ui.post(()->{running=false;status.setText(result);code.setText("");update();});
        });
    }
    @Override public void onResume(){super.onResume();ui.post(poll);}
    @Override public void onPause(){ui.removeCallbacks(poll);super.onPause();}
}
