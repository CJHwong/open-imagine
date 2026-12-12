package com.hoss.open_imagine_phone

import android.graphics.Bitmap
import android.net.Uri
import android.os.Message
import android.view.View
import android.webkit.ConsoleMessage
import android.webkit.GeolocationPermissions
import android.webkit.JsPromptResult
import android.webkit.JsResult
import android.webkit.PermissionRequest
import android.webkit.ValueCallback
import android.webkit.WebView
import android.webkit.WebViewClient
import io.flutter.embedding.engine.plugins.FlutterPlugin
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import io.flutter.plugins.webviewflutter.WebChromeClientProxyApi.SecureWebChromeClient
import io.flutter.plugins.webviewflutter.WebViewFlutterAndroidExternalApi
import io.flutter.plugins.webviewflutter.WebViewProxyApi.WebViewPlatformView

/**
 * Android WebView draws a large grey play image over a clip until its first frame or the
 * page's own poster arrives, because WebChromeClient.getDefaultVideoPoster returns null.
 * webview_flutter_android 4.14.1 has no setting for it, so this wraps the plugin's client.
 *
 * The wrapper cannot replace that client. The plugin's WebView accepts only a
 * SecureWebChromeClient, and only the plugin's own instance is registered with Dart, so the
 * file selector and the microphone prompt must still reach it. The wrapper forwards every
 * callback that the plugin's client overrides in 4.14.1. Check that list on a plugin upgrade.
 */
class BlankPosterChromeClient(
    private val plugin: SecureWebChromeClient,
) : SecureWebChromeClient() {

    override fun getDefaultVideoPoster(): Bitmap = blank

    // The plugin marks this parameter @NonNull, so Kotlin allows no nullable override. Its only
    // caller, WebViewPlatformView, passes a client it creates in its constructor.
    override fun setWebViewClient(webViewClient: WebViewClient) {
        super.setWebViewClient(webViewClient)
        plugin.setWebViewClient(webViewClient)
    }

    override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: Message): Boolean =
        plugin.onCreateWindow(view, isDialog, isUserGesture, resultMsg)

    override fun onProgressChanged(view: WebView, newProgress: Int) =
        plugin.onProgressChanged(view, newProgress)

    override fun onShowCustomView(view: View?, callback: CustomViewCallback?) =
        plugin.onShowCustomView(view, callback)

    override fun onHideCustomView() = plugin.onHideCustomView()

    override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) =
        plugin.onGeolocationPermissionsShowPrompt(origin, callback)

    override fun onGeolocationPermissionsHidePrompt() = plugin.onGeolocationPermissionsHidePrompt()

    override fun onShowFileChooser(
        webView: WebView,
        filePathCallback: ValueCallback<Array<Uri>>,
        fileChooserParams: FileChooserParams,
    ): Boolean = plugin.onShowFileChooser(webView, filePathCallback, fileChooserParams)

    override fun onPermissionRequest(request: PermissionRequest) = plugin.onPermissionRequest(request)

    override fun onConsoleMessage(consoleMessage: ConsoleMessage?): Boolean =
        plugin.onConsoleMessage(consoleMessage)

    override fun onJsAlert(view: WebView?, url: String?, message: String?, result: JsResult?): Boolean =
        plugin.onJsAlert(view, url, message, result)

    override fun onJsConfirm(view: WebView?, url: String?, message: String?, result: JsResult?): Boolean =
        plugin.onJsConfirm(view, url, message, result)

    override fun onJsPrompt(
        view: WebView?,
        url: String?,
        message: String?,
        defaultValue: String?,
        result: JsPromptResult?,
    ): Boolean = plugin.onJsPrompt(view, url, message, defaultValue, result)

    private companion object {
        // A new bitmap holds transparent pixels, so the page shows through until the first frame.
        val blank: Bitmap by lazy { Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888) }
    }
}

/** Puts [BlankPosterChromeClient] on the WebView that Dart names by its identifier. */
class VideoPoster : FlutterPlugin, MethodChannel.MethodCallHandler {

    private var binding: FlutterPlugin.FlutterPluginBinding? = null
    private var channel: MethodChannel? = null

    override fun onAttachedToEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        this.binding = binding
        channel = MethodChannel(binding.binaryMessenger, "open_imagine/webview").also {
            it.setMethodCallHandler(this)
        }
    }

    override fun onDetachedFromEngine(binding: FlutterPlugin.FlutterPluginBinding) {
        channel?.setMethodCallHandler(null)
        channel = null
        this.binding = null
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        if (call.method != "blankVideoPoster") {
            result.notImplemented()
            return
        }
        val view = findWebView(call.argument<Number>("webView")?.toLong())
        // The plugin's own view keeps its current client in a field, on every Android version.
        val current = view?.webChromeClient as? SecureWebChromeClient
        if (view == null || current == null) {
            result.error("no-webview", "the studio WebView was not found", null)
            return
        }
        if (current !is BlankPosterChromeClient) {
            view.webChromeClient = BlankPosterChromeClient(current)
        }
        result.success(null)
    }

    private fun findWebView(identifier: Long?): WebViewPlatformView? {
        val attached = binding ?: return null
        if (identifier == null) return null
        return WebViewFlutterAndroidExternalApi.getWebView(attached, identifier) as? WebViewPlatformView
    }
}
