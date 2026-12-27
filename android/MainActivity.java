package space.example.codexdesk;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.provider.MediaStore;
import java.util.ArrayList;
import android.graphics.Color;
import android.os.Bundle;
import android.view.*;
import android.webkit.*;
import android.widget.*;

public final class MainActivity extends Activity {
    private AppUpdate updater;
    private static final String HOME = "https://codex.example.com/";
    private WebView browser;
    private ValueCallback<Uri[]> picker;

    private void addImage(ArrayList<Uri> list, Uri uri) {
        if (uri != null && "content".equals(uri.getScheme()) && list.size()<4) {
            try {
                String type=getContentResolver().getType(uri);
                if ("image/png".equals(type)||"image/jpeg".equals(type)||"image/webp".equals(type)) list.add(uri);
            } catch (SecurityException | IllegalArgumentException ignored) { }
        }
    }
    @Override protected void onActivityResult(int code, int result, Intent data) {
        super.onActivityResult(code,result,data);
        if (code!=41 || picker==null) return;
        ArrayList<Uri> list=new ArrayList<>();
        if (result==RESULT_OK && data!=null) {
            if (data.getClipData()!=null) {
                for(int i=0; i<data.getClipData().getItemCount() && list.size()<4; i++)
                    addImage(list,data.getClipData().getItemAt(i).getUri());
            } else addImage(list,data.getData());
            int picked=data.getClipData()==null?1:data.getClipData().getItemCount();
            if(list.size()!=picked){
                list.clear();
                Toast.makeText(this,"请选最多 4 张 JPG、PNG 或 WebP 图片",Toast.LENGTH_LONG).show();
            }
        }
        picker.onReceiveValue(list.isEmpty()?null:list.toArray(new Uri[0]));
        picker=null;
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        updater=new AppUpdate(this);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(Color.rgb(255,255,255));
        setContentView(root);
        getWindow().getDecorView().setSystemUiVisibility(
            View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR | View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        if (android.os.Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v, insets) -> {
                android.graphics.Insets i = insets.getInsets(WindowInsets.Type.systemBars()
                    | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left,i.top,i.right,i.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            getWindow().setStatusBarColor(Color.WHITE);
            getWindow().setNavigationBarColor(Color.WHITE);
        }
        browser = new WebView(this);
        root.addView(browser, new FrameLayout.LayoutParams(-1,-1));
        Button retry = new Button(this);
        retry.setText("网络不可用，点此重试");
        retry.setVisibility(View.GONE);
        root.addView(retry,new FrameLayout.LayoutParams(-2,-2,Gravity.CENTER));
        retry.setOnClickListener(v -> {
            retry.setVisibility(View.GONE);
            browser.setVisibility(View.VISIBLE);
            browser.loadUrl(HOME);
        });
        WebSettings s = browser.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        s.setUserAgentString(s.getUserAgentString()+" CodexDeskAndroid/3.0.14 AppUpdate/2");
        CookieManager.getInstance().setAcceptThirdPartyCookies(browser,false);
        browser.setWebChromeClient(new WebChromeClient(){
            @Override public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (!HOME.equals(view.getUrl())) return false;
                if(picker!=null) picker.onReceiveValue(null);
                picker=cb;
                // The system photo picker also ships on some older Android devices.
                // Only selected content URIs are granted to the app.
                if(android.os.Build.VERSION.SDK_INT>=30){
                    Intent photos=new Intent(MediaStore.ACTION_PICK_IMAGES).setType("image/*")
                        .putExtra(MediaStore.EXTRA_PICK_IMAGES_MAX,4);
                    try {
                        startActivityForResult(photos,41);
                        return true;
                    } catch(android.content.ActivityNotFoundException | SecurityException ignored) {
                        // Use the document picker if the photo picker is unavailable.
                    }
                }
                Intent intent=new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("image/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true)
                    .putExtra(Intent.EXTRA_MIME_TYPES,new String[]{"image/jpeg","image/png","image/webp"});
                try { startActivityForResult(intent,41); }
                catch(android.content.ActivityNotFoundException | SecurityException ex){
                    picker=null; cb.onReceiveValue(null);
                    Toast.makeText(MainActivity.this,"无法打开相册，请检查系统图片选择器",Toast.LENGTH_SHORT).show();
                }
                return true;
            }
        });
        browser.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                Uri u=r.getUrl();
                if (!"GET".equals(r.getMethod()) || !u.toString().startsWith(HOME)) return null;
                String file=u.getPath().substring(1);
                if (file.isEmpty()) file="index.html";
                if (!java.util.Arrays.asList("index.html","app.js","style.css","mark.svg","replies.js","markdown-it.min.js").contains(file)) return null;
                String mime=file.endsWith(".js")?"application/javascript":file.endsWith(".css")?"text/css":file.endsWith(".svg")?"image/svg+xml":"text/html";
                try {
                    WebResourceResponse res=new WebResourceResponse(mime,"UTF-8",getAssets().open(file));
                    java.util.Map<String,String> headers=new java.util.HashMap<>();
                    headers.put("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; object-src 'none'; base-uri 'none'");
                    headers.put("Cache-Control","no-store");
                    res.setResponseHeaders(headers);
                    return res;
                } catch (java.io.IOException e) {return null;}
            }
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                if(r.isForMainFrame() && r.getUrl().toString().startsWith(AppUpdate.BASE)) {
                    if(r.hasGesture() && HOME.equals(v.getUrl())){
                        updater.action(r.getUrl().toString().substring(AppUpdate.BASE.length()));
                    }
                    return true;
                }
                return !HOME.equals(r.getUrl().toString());
            }
            @Override public void onPageFinished(WebView v,String url) {
                if(HOME.equals(url)) updater.onLaunch();
            }
            private void offline() {
                browser.setVisibility(View.GONE);
                retry.setVisibility(View.VISIBLE);
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame()) offline();
            }
            @Override public void onReceivedHttpError(WebView v, WebResourceRequest r, WebResourceResponse e) {
                if (r.isForMainFrame()) offline();
            }
        });
        browser.loadUrl(HOME);
    }

    void showUpdate(String json) {
        if(browser!=null && HOME.equals(browser.getUrl()))
            browser.evaluateJavascript("window.renderUpdate && window.renderUpdate("+json+")",null);
    }

    @Override public void onBackPressed() {
        browser.evaluateJavascript("Boolean(window.goBack && window.goBack())",
            value -> { if (!"true".equals(value)) moveTaskToBack(true); });
    }

    @Override protected void onResume() { super.onResume(); updater.resume(); }
    @Override protected void onPause() {
        CookieManager.getInstance().flush();
        super.onPause();
    }
    @Override protected void onDestroy() {
        if(picker!=null){picker.onReceiveValue(null);picker=null;}
        updater.close();
        browser.destroy();
        super.onDestroy();
    }
}
