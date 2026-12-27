package space.example.codexdesk;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.*;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import android.provider.Settings;

import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

/** Manual, same-app updates. No URL, file name or version is supplied by the WebView. */
public final class AppUpdate {
    static final String BASE = "https://codex.example.com/download/";
    static final String MIME = "application/vnd.android.package-archive";
    private final MainActivity owner;
    private final File apk;
    private AlertDialog dialog;
    private volatile int epoch;
    private boolean waiting;
    private int verifiedCode;
    private PackageInfo installed;

    AppUpdate(MainActivity activity) {
        owner = activity;
        apk = file(activity);
    }

    static File file(Context context) { return new File(context.getCacheDir(),"verified-update.apk"); }
    static Uri uri(Context context) {
        return Uri.parse("content://"+context.getPackageName()+".updates/update.apk");
    }

    private boolean alive(int token) {
        return token == epoch && !owner.isFinishing() && !owner.isDestroyed();
    }

    void close() {
        epoch++;
        if (dialog != null) dialog.dismiss();
    }

    private void message(String title, String detail) {
        if (dialog != null) dialog.dismiss();
        dialog = new AlertDialog.Builder(owner).setTitle(title).setMessage(detail)
                .setPositiveButton("知道了",null).show();
    }

    private Release release;
    private String phase="idle";
    private long received;

    void report(String state,long count) {
        phase=state;
        received=count;
        refresh();
    }

    void onLaunch() {
        if (phase.equals("idle")) action("check");
        else refresh();
    }

    void refresh() {
        try {
            JSONObject info = new JSONObject();
            info.put("phase",phase);
            info.put("current",owner.getPackageManager().getPackageInfo(owner.getPackageName(),0).versionName);
            if(release!=null){
                info.put("version",release.version);
                info.put("total",release.bytes);
                info.put("received",received);
            }
            owner.showUpdate(info.toString());
        } catch(Exception ignored) { }
    }

    void action(String action) {
        if(waiting || phase.equals("downloading") || phase.equals("checking")) return;
        if(action.equals("check")) check();
        else if(action.equals("download") && phase.equals("available") && release!=null) download(release);
        else if(action.equals("install") && phase.equals("ready")) install();
    }

    private static HttpURLConnection open(String name) throws IOException {
        HttpURLConnection c = (HttpURLConnection)new URL(BASE+name).openConnection();
        c.setConnectTimeout(12000);
        c.setReadTimeout(30000);
        c.setUseCaches(false);
        c.setRequestProperty("Cache-Control","no-cache");
        c.setInstanceFollowRedirects(false);
        if (c.getResponseCode()!=200) {
            c.disconnect();
            throw new IOException();
        }
        return c;
    }

    static final class Release {
        final int code;
        final String name,version,hash;
        final long bytes;
        Release(JSONObject obj) throws Exception {
            code=obj.getInt("code");
            name=obj.getString("name");
            version=obj.getString("version");
            bytes=obj.getLong("bytes");
            hash=obj.getString("sha256");
            if (!version.matches("[0-9]+(\\.[0-9]+){1,3}") || !name.equals("CodexDesk-"+version+".apk")
                    || !hash.matches("[a-f0-9]{64}") || bytes<=0 || bytes>1000000000L || code<=0)
                throw new IOException();
        }
    }

    @SuppressWarnings("deprecation")
    void check() {
        if (waiting || (dialog!=null && dialog.isShowing())) return;
        final int token=++epoch;
        final Release ready=phase.equals("ready") && verifiedCode>0 && apk.isFile() ? release : null;
        release=null; verifiedCode=0; report("checking",0);
        new Thread(()->{
            try {
                installed=owner.getPackageManager().getPackageInfo(owner.getPackageName(),PackageManager.GET_SIGNATURES);
                HttpURLConnection c=open("versions.json");
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){
                    byte[] buffer=new byte[4096];
                    for(int n; (n=in.read(buffer))!=-1;) {
                        if(out.size()+n>65536)throw new IOException();
                        out.write(buffer,0,n);
                    }
                } finally { c.disconnect(); }
                Release r=new Release(new JSONArray(out.toString("UTF-8")).getJSONObject(0));
                owner.runOnUiThread(()->{
                    if(!alive(token))return;
                    release=r;
                    if(ready!=null && ready.code==r.code && ready.name.equals(r.name)
                            && ready.hash.equals(r.hash) && ready.bytes==r.bytes){
                        verifiedCode=r.code;
                        report("ready",r.bytes);
                    }else report(r.code<=installed.versionCode?"latest":"available",0);
                });
            } catch(Exception ex) {
                owner.runOnUiThread(()->{
                    if(!alive(token))return;
                    if(ready==null)report("error",0);
                    else{
                        release=ready;
                        verifiedCode=ready.code;
                        report("ready",ready.bytes);
                    }
                });
            }
        },"check-update").start();
    }

    @SuppressWarnings("deprecation")
    private void download(Release r) {
        int token=++epoch;
        report("downloading",0);
        new Thread(()->{
            File tmp=null;
            try {
                tmp=File.createTempFile("download-",".apk",owner.getCacheDir());
                MessageDigest md=MessageDigest.getInstance("SHA-256");
                HttpURLConnection c=open(r.name);
                try(InputStream in=c.getInputStream(); FileOutputStream stream=new FileOutputStream(tmp)){
                    long total=0;
                    int last=-1;
                    byte[] buffer=new byte[65536];
                    for(int n;(n=in.read(buffer))!=-1;){
                        if(token!=epoch)return;
                        if((total+=n)>r.bytes)throw new IOException();
                        md.update(buffer,0,n);
                        stream.write(buffer,0,n);
                        int pct=(int)(total*100/r.bytes);
                        if(pct!=last){last=pct; long nbytes=total; owner.runOnUiThread(()->{if(alive(token))report("downloading",nbytes);});}
                    }
                    if(total!=r.bytes)throw new IOException();
                } finally { c.disconnect(); }
                StringBuilder digest=new StringBuilder();
                for(byte b:md.digest())digest.append(String.format(Locale.US,"%02x",b&255));
                if(!r.hash.equals(digest.toString()))throw new SecurityException();
                PackageInfo next=owner.getPackageManager().getPackageArchiveInfo(tmp.getPath(),PackageManager.GET_SIGNATURES);
                if(next==null || !owner.getPackageName().equals(next.packageName)
                        || next.versionCode!=r.code || !r.version.equals(next.versionName)
                        || r.code<=installed.versionCode || next.signatures==null || next.signatures.length!=1
                        || !Arrays.equals(next.signatures,installed.signatures))throw new SecurityException();
                synchronized(this) {
                    if(token!=epoch)return;
                    if(!tmp.renameTo(apk))throw new IOException();
                }
                owner.runOnUiThread(()->{
                    if(!alive(token))return;
                    verifiedCode=r.code;
                    report("ready",r.bytes);
                });
            } catch(Exception ex){
                owner.runOnUiThread(()->{
                    if(alive(token))report("error",0);
                });
            } finally { if(tmp!=null)tmp.delete(); }
        },"download-update").start();
    }

    private void install() {
        if(!apk.isFile() || verifiedCode==0){report("error",0);message("请重新检查更新","安装包已失效。");return;}
        if(!owner.getPackageManager().canRequestPackageInstalls()){
            dialog=new AlertDialog.Builder(owner).setTitle("允许安装更新")
                .setMessage("安装包已通过校验。请在系统设置中允许此应用安装更新，然后返回继续。")
                .setNegativeButton("取消",null).setPositiveButton("打开设置",(d,i)->{
                    try {
                        waiting=true;
                        owner.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:"+owner.getPackageName())));
                    } catch(RuntimeException ex){waiting=false;message("无法打开设置","请在系统设置里允许安装未知应用。");}
                }).show();
            return;
        }
        try {
            owner.startActivity(new Intent(Intent.ACTION_VIEW).setDataAndType(uri(owner),MIME)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION));
        } catch(RuntimeException ex){message("无法启动安装","请从官网下载最新版。");}
    }

    void resume() {
        if(!waiting)return;
        waiting=false;
        if(owner.getPackageManager().canRequestPackageInstalls())install();
        else message("已取消更新","你可以继续使用当前版本。");
    }

    /** The system installer receives read access to exactly one verified APK. */
    public static final class Provider extends ContentProvider {
        @Override public boolean onCreate(){return true;}
        private File resolve(Uri value) {
            if(!uri(getContext()).equals(value))throw new SecurityException();
            return file(getContext());
        }
        @Override public String getType(Uri value){resolve(value);return MIME;}
        @Override public ParcelFileDescriptor openFile(Uri value,String mode) throws FileNotFoundException{
            if(!"r".equals(mode))throw new SecurityException();
            return ParcelFileDescriptor.open(resolve(value),ParcelFileDescriptor.MODE_READ_ONLY);
        }
        @Override public Cursor query(Uri value,String[] columns,String where,String[] args,String order){
            File f=resolve(value);
            if(columns==null)columns=new String[]{OpenableColumns.DISPLAY_NAME,OpenableColumns.SIZE};
            MatrixCursor result=new MatrixCursor(columns);
            MatrixCursor.RowBuilder row=result.newRow();
            for(String col:columns){
                if(OpenableColumns.SIZE.equals(col))row.add(f.length());
                else if(OpenableColumns.DISPLAY_NAME.equals(col))row.add("update.apk");
                else row.add(null);
            }
            return result;
        }
        @Override public Uri insert(Uri u,ContentValues v){throw new UnsupportedOperationException();}
        @Override public int update(Uri u,ContentValues v,String w,String[] a){throw new UnsupportedOperationException();}
        @Override public int delete(Uri u,String w,String[] a){throw new UnsupportedOperationException();}
    }
}
