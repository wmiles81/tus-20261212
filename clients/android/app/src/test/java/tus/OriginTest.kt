package tus

import java.net.URI
import org.junit.Test
import org.junit.Assert.*

class OriginTest {
    @Test fun origin() {
        val home = URI("https://desk.test")
        assertTrue(allows(home.resolve("/api/desk"), home))
        listOf("https://desk.test.example", "http://desk.test", "https://desk.test:444",
            "https://user@desk.test", "https://desk.test@other.test", "file:///desk.test")
            .forEach { assertFalse(allows(URI(it), home)) }
    }
    @Test fun revoked() { assertFalse(canReveal(true, 403)) }

    @Test fun exactAuthority() {
        val home = URI("https://desk.test/")
        assertEquals(home, privateOrigin("https://desk.test:443"))
        assertTrue(allows(home.resolve("#agents"), home))
        assertFalse(allows(home, URI("http://desk.test:443")))
        assertNotEquals(profileName(home), profileName(URI("https://desk.test:8443/")))
        assertEquals(profileName(home), profileName(URI("https://desk.test:443")))
    }

    @Test fun invalidSetup() {
        listOf("https://127.0.0.1", "https://a.localhost", "https://desk.test:0",
            "https://desk.test:65536", "https://desk.test:0443", "https://desk.test/path",
            "https://desk.test#evil", "https://desk.test?x", "https://DESK.test",
            "https://user@desk.test", "https://desk.test.", "https://desk.test\n")
            .forEach { assertNull(it, privateOrigin(it)) }
    }

    @Test fun onlyActiveSuccess() {
        assertTrue(canReveal(true, 200))
        assertFalse(canReveal(false, 200))
        listOf(0, 204, 301, 401, 403, 500).forEach { assertFalse(canReveal(true, it)) }
    }
}
