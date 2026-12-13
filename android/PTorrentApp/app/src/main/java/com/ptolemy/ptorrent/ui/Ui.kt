package com.ptolemy.ptorrent.ui

import android.content.Context
import android.graphics.Color
import android.text.Html
import android.text.method.LinkMovementMethod
import android.util.TypedValue
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.graphics.ColorUtils
import androidx.core.widget.NestedScrollView
import com.google.android.material.color.MaterialColors
import com.google.android.material.button.MaterialButton
import com.ptolemy.ptorrent.logic.Tint
import com.ptolemy.ptorrent.R

fun Context.dp(n: Int): Int = (n * resources.displayMetrics.density + 0.5f).toInt()

fun colorOf(ctx: Context, attr: Int, fallback: Int = Color.GRAY): Int = MaterialColors.getColor(ctx, attr, fallback)

fun tintColor(ctx: Context, t: Tint): Int? = when (t) {
    Tint.RUN -> ctx.getColor(R.color.tint_run); Tint.DONE -> ctx.getColor(R.color.tint_done); Tint.MISSING -> ctx.getColor(R.color.tint_missing); Tint.NONE -> null
}

/** The card's surface with a status tint mixed in (running pink, finished blue, files missing red), as the web page and the desktop face tint a row. */
fun tinted(ctx: Context, t: Tint): Int {
    val base = colorOf(ctx, com.google.android.material.R.attr.colorSurface)
    val c = tintColor(ctx, t) ?: return base
    return ColorUtils.blendARGB(base, c, if (t == Tint.MISSING) 0.38f else 0.22f)
}

fun html(s: String): CharSequence = Html.fromHtml(s, Html.FROM_HTML_MODE_COMPACT)
fun esc(s: String): String = android.text.TextUtils.htmlEncode(s)

/** A definition list as HTML (keys bold, values escaped) for a selectable text view. */
fun kvHtml(rows: List<Pair<String, Any?>>): String = rows.joinToString("") { (k, v) ->
    val t = when (v) { null, org.json.JSONObject.NULL, "" -> "–"; else -> v.toString() }
    "<p><b>${esc(k)}</b><br>${esc(t).replace("\n", "<br>")}</p>"
}

/**
 * A bounded scroll container with a vertical box in it: the ONLY scroll container of its window (no ancestor scrolls), so its bar sizes itself from its own content.
 * Inflate it ([ScrollBox.create]); do not construct it: the scrollbar's drawable comes from the XML attribute.
 */
class ScrollBox @JvmOverloads constructor(ctx: Context, attrs: android.util.AttributeSet? = null) : NestedScrollView(ctx, attrs) {
    val box = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL; setPadding(ctx.dp(12), ctx.dp(8), ctx.dp(12), ctx.dp(24)) }
    init { addView(box, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT) }
    fun add(v: View, topMargin: Int = 6): View { box.addView(v, LinearLayout.LayoutParams(-1, -2).also { it.topMargin = context.dp(topMargin) }); return v }
    companion object { fun create(ctx: Context): ScrollBox = android.view.LayoutInflater.from(ctx).inflate(R.layout.view_scrollbox, null, false) as ScrollBox }
}

fun Context.recycler(adapter: androidx.recyclerview.widget.RecyclerView.Adapter<*>): androidx.recyclerview.widget.RecyclerView =
    (android.view.LayoutInflater.from(this).inflate(R.layout.view_recycler, null, false) as androidx.recyclerview.widget.RecyclerView).also {
        it.layoutManager = androidx.recyclerview.widget.LinearLayoutManager(this); it.adapter = adapter
    }

fun Context.label(text: CharSequence, style: Int = com.google.android.material.R.style.TextAppearance_Material3_BodyMedium, selectable: Boolean = false): TextView =
    TextView(this).apply { setTextAppearance(style); this.text = text; setTextIsSelectable(selectable); movementMethod = LinkMovementMethod.getInstance() }

fun Context.button(text: String, onClick: () -> Unit): MaterialButton = MaterialButton(this).apply { this.text = text; isAllCaps = false; setOnClickListener { onClick() } }

fun TextView.setHeadline() = setTextAppearance(com.google.android.material.R.style.TextAppearance_Material3_TitleLarge)

fun sp(ctx: Context, v: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, v, ctx.resources.displayMetrics)

/** An outlined text field. [password] hides it; [multiline] allows several lines. Returns the layout (add this) and the edit text (read this). */
fun Context.input(hint: String, password: Boolean = false, multiline: Boolean = false, text: String = ""): Pair<com.google.android.material.textfield.TextInputLayout, com.google.android.material.textfield.TextInputEditText> {
    val e = com.google.android.material.textfield.TextInputEditText(this).apply {
        setText(text)
        inputType = when { password -> android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
            multiline -> android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE; else -> android.text.InputType.TYPE_CLASS_TEXT }
        if (multiline) { minLines = 2; maxLines = 8 } else setSingleLine()
    }
    return com.google.android.material.textfield.TextInputLayout(this).apply { this.hint = hint; boxBackgroundMode = com.google.android.material.textfield.TextInputLayout.BOX_BACKGROUND_OUTLINE; addView(e) } to e
}

fun Context.heading(text: String) = label(text, com.google.android.material.R.style.TextAppearance_Material3_TitleMedium)
fun Context.note(text: CharSequence) = label(text, com.google.android.material.R.style.TextAppearance_Material3_BodySmall)

/** A row of buttons that scrolls sideways when it is wider than the screen (never wraps off-screen). */
fun Context.buttonRow(vararg buttons: View): View = android.widget.HorizontalScrollView(this).apply {
    isHorizontalScrollBarEnabled = false
    addView(LinearLayout(context).apply { orientation = LinearLayout.HORIZONTAL; buttons.forEach { addView(it, LinearLayout.LayoutParams(-2, -2).also { p -> p.marginEnd = context.dp(6) }) } })
}

fun bitmapFromDataUrl(url: String): android.graphics.Bitmap? = try {
    val b = android.util.Base64.decode(url.substringAfter(','), android.util.Base64.DEFAULT); android.graphics.BitmapFactory.decodeByteArray(b, 0, b.size)
} catch (_: Exception) { null }
