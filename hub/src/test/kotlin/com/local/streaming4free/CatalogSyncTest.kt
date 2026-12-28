package com.local.streaming4free

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File

class CatalogSyncTest {
    @get:Rule val tmp = TemporaryFolder()

    private val commit = "0123456789abcdef0123456789abcdef01234567"

    private fun catalog(at: Long, vararg ids: String) = JSONObject().put("checked", "2026-12-25").put("at", at).put("rows", org.json.JSONArray().put(
        JSONObject().put("cat", "live").put("row", "fra").put("items", org.json.JSONArray(ids.map { JSONObject().put("n", it).put("u", "https://e.org/$it").put("id", it) })))).toString()

    private fun manifest(text: String, sha: String = sha256(text.toByteArray()), commit: String = this.commit, file: String = "catalog-lab.json") = JSONObject(text).let { o ->
        """{"v":1,"editions":{"lab":{"file":"$file","commit":"$commit","at":${o.getLong("at")},"channels":${Catalog.size(o)},"ids":"${Catalog.ids(o)}","sha256":"$sha"}}}"""
    }

    @Test fun `only the very file of the manifest is taken`() {
        val text = catalog(2, "a", "b")
        val p = Catalog.published(manifest(text), "lab")!!
        assertEquals("https://raw.githubusercontent.com/searadacunha/IPTV4FREE/$commit/catalog-lab.json", p.url)
        assertTrue(Catalog.matches(text, p))
        assertFalse("another file", Catalog.matches(catalog(2, "a", "c"), p))
        assertFalse("cut or changed on the way", Catalog.matches("$text ", p))
        assertNull("no public edition in it: never the lab's instead", Catalog.published(manifest(text), "public"))
        assertNull("a branch moves, a commit does not", Catalog.published(manifest(text, commit = "health"), "lab"))
        assertNull(Catalog.published(manifest(text, file = "../../../x/y.json"), "lab"))
        assertNull("a portal page", Catalog.published("<html>login</html>", "lab"))
    }

    @Test fun `the digest of the ids is the one tools catalog_sync computes`() {
        // printf 'a\nb\n\u00e9' | shasum -a 256: also in tools/tests/test_catalog_sync.py
        val expected = "304e68ef0e0ff11cfc1cfc839baaf0d761d926dc8053b655a54aeb3d5940f463"
        assertEquals(expected, Catalog.ids(JSONObject(catalog(1, "b", "\u00e9", "a"))))
        assertEquals(expected, Catalog.ids(JSONObject(catalog(9, "a", "b", "\u00e9", "b"))))
    }

    @Test fun `offline the last good catalog stays, and a broken one gives way to the one before`() {
        val dir = tmp.root
        val shipped = JSONObject(catalog(1, "a"))
        assertNull(Catalog.stored(dir, shipped))
        val (second, third) = catalog(2, "a", "b") to catalog(3, "a", "b", "c")
        Catalog.store(dir, second)
        assertEquals(second, Catalog.stored(dir, shipped)!!.first)
        Catalog.store(dir, third)
        assertEquals(third, Catalog.stored(dir, shipped)!!.first)

        Catalog.setAside(dir, 1_000_000_000_000) // the app never finished loading it
        assertEquals(second, Catalog.stored(dir, shipped)!!.first)
        val sha = sha256(third.toByteArray())
        assertTrue("not brought straight back", Catalog.refused(dir, sha, 1_000_000_000_000 + 3600_000))
        assertFalse("tried again the next day", Catalog.refused(dir, sha, 1_000_000_000_000 + 25 * 3600_000))
        assertFalse("another version is welcome", Catalog.refused(dir, sha256(second.toByteArray()), 1_000_000_000_000 + 3600_000))

        File(dir, "catalog.json").writeText(third.take(40)) // cut by a power failure
        assertEquals(second, Catalog.stored(dir, shipped)!!.first)
        assertNull("an app shipped with a newer catalog uses its own", Catalog.stored(dir, JSONObject(catalog(5, "a"))))
    }

    @Test fun `what comes with the channels does not disturb older apps`() {
        val o = JSONObject(catalog(2, "a")).put("registry", JSONObject().put("channels", org.json.JSONArray()))
        assertNotNull(Catalog.accept(o.toString(), JSONObject(catalog(1, "a"))))
        assertTrue(Catalog.state("lab", o.toString() to o).startsWith("catalog-sync lab at=2 channels=1 ids="))
    }
}
