package com.ptolemy.ptorrent

import com.ptolemy.ptorrent.logic.Viewport
import org.junit.Assert.*
import org.junit.Test

/** The Yoga-nes-viewport model itself, tested as the skill tests it (clamp, flush, thumb, sweep), on the NES archetypes. */
class ViewportTest {
    private fun sound(ch: Int, vh: Int, row: Int = 1, track: Int = 400) {
        val v = Viewport(ch, vh, row)
        assertEquals(maxOf(0, ch - vh), v.maxOy)
        v.set(-1_000_000); assertEquals(0, v.oy); v.set(1_000_000); assertEquals(v.maxOy, v.oy)
        v.top(); val t0 = v.thumb(track)
        if (ch <= vh) { assertFalse(t0.first); return }
        assertTrue(t0.first); assertEquals(0, t0.third)
        v.bottom(); val t1 = v.thumb(track)
        assertEquals(track - t1.second, t1.third)
        assertEquals(Math.round(track.toDouble() * vh / ch).toInt().coerceIn(1, track), t1.second)
        v.top(); var steps = 0
        val seen = HashSet<Int>()
        while (true) {
            for (r in v.oy / row..(v.oy + vh - 1) / row) if (r < (ch + row - 1) / row) seen.add(r)
            if (v.oy >= v.maxOy) break
            val before = v.oy; v.pageDown(); assertTrue(v.oy <= v.maxOy); assertTrue(v.oy > before); assertTrue(++steps < ch + 2)
        }
        assertEquals(((ch + row - 1) / row), seen.size)                                 // every row crossed the viewport
    }

    @Test fun screen_locked_hides_the_bar() = sound(240, 240)
    @Test fun short_content_is_a_noop() = sound(100, 240)
    @Test fun vertical_scroller() = sound(5000, 240)
    @Test fun a_partial_last_page() = sound(1001, 240)
    @Test fun rows_of_48_px() = sound(48 * 123, 800, 48)
    @Test fun one_pixel_more_than_a_screen() = sound(241, 240)
    @Test fun empty() = sound(0, 240)

    @Test fun thumb_is_a_function_of_the_offset_alone() {
        val v = Viewport(1000, 100); v.set(450)
        val a = v.thumb(200)
        v.set(0); v.set(450)
        assertEquals(a, v.thumb(200))
    }

    @Test fun growth_while_pinned_lengthens_the_content_and_shrinks_the_thumb_without_jumping() {
        val v = Viewport(1000, 100); v.bottom(); val len0 = v.thumb(200).second
        v.ch = 1500; v.bottom()
        assertEquals(1400, v.oy); assertTrue(v.thumb(200).second < len0)
    }
}
