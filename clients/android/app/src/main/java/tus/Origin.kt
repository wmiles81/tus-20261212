package tus

import java.net.URI
import java.security.MessageDigest

// Match tus/remote.py before WebView can canonicalize any user input.
private val address = Regex("""https://((?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})(?::([1-9][0-9]{0,4}))?/?""")

fun privateOrigin(input: String): URI? {
    if (input.length > 268) return null
    val (host, digits) = address.matchEntire(input)?.destructured ?: return null
    val port = digits.toIntOrNull() ?: 443
    if (host.length > 253 || host.endsWith(".localhost") || port > 65535) return null
    return URI("https://$host" + (if (port == 443) "" else ":$port") + "/")
}

private val URI.httpsPort get() = if (port == -1) 443 else port

fun allows(url: URI, origin: URI): Boolean {
    val approved = privateOrigin(origin.toString()) ?: return false
    return url.scheme == "https" && url.host == approved.host &&
        url.rawUserInfo == null && url.httpsPort == approved.httpsPort
}

// Cookies are not port scoped. A WebView profile belongs to exactly one HTTPS origin.
fun profileName(origin: URI): String {
    val canonical = requireNotNull(privateOrigin(origin.toString()))
    return MessageDigest.getInstance("SHA-256").digest(canonical.toASCIIString().toByteArray())
        .joinToString("") { "%02x".format(it) }
}

fun canReveal(active: Boolean, sessionStatus: Int) = active && sessionStatus == 200
