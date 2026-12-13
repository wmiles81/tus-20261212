package tus

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Color
import android.net.http.SslError
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.view.WindowManager
import android.webkit.*
import android.widget.*
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.net.URI

class DeskActivity : Activity() {
    private val preferences by lazy { getPreferences(MODE_PRIVATE) }
    private val address get() = preferences.getString("address", "").orEmpty()
    private lateinit var root: FrameLayout
    private lateinit var cover: TextView
    private var desk: WebView? = null
    private var active = false
    private var loaded = false
    private var generation = 0L
    private val teal = Color.rgb(23, 95, 91)
    private val ink = Color.rgb(21, 41, 41)
    private fun dp(size: Int) = (size * resources.displayMetrics.density).toInt()

    override fun onCreate(state: Bundle?) {
        super.onCreate(state)
        if (address.isNotEmpty()) protectWindow()
        WebView.setWebContentsDebuggingEnabled(false)
        root = FrameLayout(this).apply {
            fitsSystemWindows = true
            setBackgroundColor(Color.WHITE)
            importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS
            importantForContentCapture = View.IMPORTANT_FOR_CONTENT_CAPTURE_NO_EXCLUDE_DESCENDANTS
        }
        setContentView(root)
        privateOrigin(address)?.let { connect(it) } ?: setup()
    }

    // Only the empty first-run instructions may be captured. Never drop the flag.
    private fun protectWindow() = window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)

    private fun button(label: String, action: () -> Unit) = Button(this).apply {
        text = label
        isAllCaps = false
        setTextColor(teal)
        setOnClickListener { action() }
    }

    private fun setup(problem: String? = null) {
        closeDesk()
        val form = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(24), dp(24), dp(24))
        }
        fun line(label: String, size: Float = 17f, color: Int = ink) {
            form.addView(TextView(this).apply {
                text = label
                textSize = size
                setTextColor(color)
                setPadding(0, dp(12), 0, dp(6))
            })
        }
        line("TUS   /   Executive Desk", 16f, teal)
        line("Setup and pairing", 28f)
        problem?.let { line(it, color = Color.rgb(156, 45, 27)) }
        line("Join the private network and verify the exact HTTPS address with the Owner.")
        val field = EditText(this).apply {
            contentDescription = "Private Desk address"
            hint = "https://desk.example.test"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI or
                InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            setSingleLine()
            setOnFocusChangeListener { _, focused -> if (focused) protectWindow() }
            setText(address)
        }
        form.addView(field)
        form.addView(button("Connect to Coltrane") {
            val origin = privateOrigin(field.text.toString())
            if (origin == null) field.error = "Use HTTPS, a lowercase DNS name and optional port. Leave out credentials and paths."
            else connect(origin)
        })
        line("Pair this device", 22f, teal)
        line("Open Access on a trusted management device. Issue a code for this app and enter it on the Desk within five minutes.")
        line("Start with companion access for inspection. Keep recovery codes on Coltrane.")
        line("Changing services? Revoke the old enrollment in Access first. Each address requires its own pairing.")
        root.addView(ScrollView(this).apply { addView(form) },
            FrameLayout.LayoutParams(minOf(dp(580), resources.displayMetrics.widthPixels), -1, Gravity.CENTER_HORIZONTAL))
    }

    private fun connect(origin: URI) {
        protectWindow()
        val web = WebView(this)
        if (WebViewFeature.isFeatureSupported(WebViewFeature.MULTI_PROFILE)) {
            WebViewCompat.setProfile(web, profileName(origin))
        } else {
            web.destroy()
            setup("Update Android System WebView to enable isolated Desk profiles.")
            return
        }
        preferences.edit().putString("address", origin.toString()).apply()
        root.removeAllViews()
        desk = web
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            cacheMode = WebSettings.LOAD_NO_CACHE
            allowFileAccess = false
            allowContentAccess = false
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            javaScriptCanOpenWindowsAutomatically = false
            setSupportMultipleWindows(true) // Reject popups in onCreateWindow, including user gestures.
            setGeolocationEnabled(false)
        }
        web.clearCache(true)
        web.isSaveEnabled = false
        web.setDownloadListener { _, _, _, _, _ -> }
        web.webChromeClient = object : WebChromeClient() {
            override fun onConsoleMessage(message: ConsoleMessage) = true
            override fun onCreateWindow(view: WebView, dialog: Boolean, gesture: Boolean, result: android.os.Message) = false
            // Keep previews inline, inside the secure window and behind its foreground cover.
            override fun onShowCustomView(view: View, callback: CustomViewCallback) = callback.onCustomViewHidden()
        }
        web.webViewClient = DeskClient(origin)
        val area = FrameLayout(this)
        area.addView(web)
        cover = TextView(this).apply {
            setBackgroundColor(Color.WHITE)
            setTextColor(ink)
            setText(R.string.checking)
            gravity = Gravity.CENTER
            isClickable = true
            isFocusableInTouchMode = true
        }
        area.addView(cover)
        root.addView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(button("Setup and pairing") { setup() }, -1, -2)
            addView(area, LinearLayout.LayoutParams(-1, 0, 1f))
        })
        hideDesk()
        web.loadUrl(origin.toString())
    }

    private inner class DeskClient(val origin: URI) : WebViewClient() {
        private fun approved(url: String, main: Boolean): Boolean {
            val uri = runCatching { URI(url) }.getOrNull() ?: return false
            return allows(uri, origin) && (!main || (uri.rawPath == "/" && uri.rawQuery == null))
        }

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            if (!request.isForMainFrame) return true
            if (!request.isRedirect && approved(request.url.toString(), true)) return false
            fail(view)
            return true
        }

        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? {
            if (approved(request.url.toString(), request.isForMainFrame) &&
                (!request.isForMainFrame || request.method == "GET")) return null
            return WebResourceResponse("text/plain", "utf-8", 403, "Blocked", emptyMap(), null)
        }

        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()
            fail(view)
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (request.isForMainFrame) fail(view)
        }

        override fun onPageStarted(view: WebView, url: String, icon: Bitmap?) {
            if (view !== desk) return
            loaded = false
            hideDesk()
            if (!approved(url, true)) fail(view)
        }

        override fun onPageFinished(view: WebView, url: String) {
            if (view !== desk || loaded) return // Hash navigation keeps the current document.
            if (!approved(url, true)) return fail(view)
            loaded = true
            if (active) refresh(view)
        }
    }

    private fun hideDesk() {
        generation++
        desk?.let {
            cover.visibility = View.VISIBLE
            it.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS
            it.isFocusable = false
            cover.requestFocus()
        }
    }

    private fun fail(web: WebView) {
        if (web !== desk) return
        hideDesk()
        web.post {
            if (web === desk) setup("Desk unavailable. Check the address and private connection. Review history for any unconfirmed action.")
        }
    }

    private fun refresh(web: WebView) {
        val attempt = ++generation
        fun current() = active && web === desk && generation == attempt
        web.postDelayed({ if (current()) fail(web) }, 25000)
        web.evaluateJavascript(checkScript(attempt), null)
        fun poll() {
            if (!current()) return
            web.evaluateJavascript("window.tusCheck?.id === $attempt ? window.tusCheck.status : 0") { result ->
                if (!current()) return@evaluateJavascript
                val status = result.toIntOrNull() ?: 0
                when {
                    status == -1 -> web.postDelayed({ poll() }, 100)
                    canReveal(active, status) || status == 401 || status == 403 -> {
                        // Wait for the cleared or refreshed DOM to replace the old compositor frame.
                        web.postVisualStateCallback(attempt, object : WebView.VisualStateCallback() {
                            override fun onComplete(requestId: Long) {
                                if (!current()) return
                                generation++
                                web.importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_AUTO
                                web.isFocusableInTouchMode = true
                                cover.visibility = View.GONE
                            }
                        })
                    }
                    else -> fail(web)
                }
            }
        }
        poll()
    }

    override fun onPause() {
        active = false
        hideDesk()
        desk?.apply {
            evaluateJavascript("window.TUS?.suspend()", null)
            onPause()
        }
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        active = true
        desk?.apply {
            onResume()
            if (loaded) refresh(this)
        }
    }

    private fun closeDesk() {
        val web = desk
        desk = null
        generation++
        loaded = false
        root.removeAllViews()
        web?.stopLoading()
        web?.destroy()
    }

    override fun onDestroy() {
        closeDesk()
        super.onDestroy()
    }
}

// Only status crosses the native boundary. Denial can reveal a cleared pairing form only.
private fun checkScript(attempt: Long) = """
    (() => {
        const check = window.tusCheck = {id:$attempt, status:-1};
        async function verify() {
            const deadline = performance.now() + 10000;
            while (typeof window.TUS?.resume !== 'function' || document.hidden) {
                if (performance.now() >= deadline || window.tusCheck !== check) return 0;
                await new Promise(resolve => setTimeout(resolve, 50));
            }
            await window.TUS.resume(null);
            const proof = localStorage.getItem('tus-proof');
            const {status} = await fetch('/api/session', {
                headers: proof ? {'X-TUS-Proof': proof} : {},
                mode:'same-origin', credentials:'same-origin', redirect:'error',
                cache:'no-store', signal:AbortSignal.timeout(10000)
            });
            if (document.hidden || document.documentElement.hasAttribute('data-suspended')) return 0;
            const session = document.querySelector('#session');
            if (status === 200 && !session.hidden) return status;
            if ((status === 401 || status === 403) && session.hidden &&
                !document.querySelector('#pair').hidden && !document.querySelector('#workspace').hasChildNodes())
                return status;
            return 0;
        }
        verify().then(status => check.status = status, () => check.status = 0);
    })()
""".trimIndent()
