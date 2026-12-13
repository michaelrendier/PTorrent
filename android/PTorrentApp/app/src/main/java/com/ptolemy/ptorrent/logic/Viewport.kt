package com.ptolemy.ptorrent.logic

/**
 * The 2D NES viewport model (Yoga-nes-viewport skill), the contract every scrolling pane of this app is tested against:
 *   content ch × viewport vh × offset oy, max_oy = max(0, ch − vh), oy always clamped, the bar a pure function of the offset.
 * Units are whatever the caller uses consistently (pixels for a RecyclerView).
 */
class Viewport(var ch: Int, var vh: Int, val rowPx: Int = 1) {
    var oy = 0
        private set
    val maxOy get() = maxOf(0, ch - vh)

    fun set(y: Int) { oy = y.coerceIn(0, maxOy) }
    fun pageDown(overlap: Int = 1) = set(oy + maxOf(1, vh - overlap * rowPx))
    fun pageUp(overlap: Int = 1) = set(oy - maxOf(1, vh - overlap * rowPx))
    fun top() = set(0)
    fun bottom() = set(maxOy)

    /** Thumb length and position on a track of [track] units: length = clamp(track·vh/ch), pos = (track − length)·oy/maxOy; hidden when nothing scrolls. */
    fun thumb(track: Int, minThumb: Int = 1): Triple<Boolean, Int, Int> {
        if (ch <= vh || maxOy <= 0) return Triple(false, track, 0)
        val len = Math.round(track.toDouble() * vh / ch).toInt().coerceIn(minThumb, track)
        val pos = Math.round((track - len).toDouble() * oy / maxOy).toInt()
        return Triple(true, len, pos)
    }
}
