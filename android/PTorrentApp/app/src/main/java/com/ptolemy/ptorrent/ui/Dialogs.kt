package com.ptolemy.ptorrent.ui

import android.content.Context
import android.text.InputType
import android.view.ViewGroup
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import com.google.android.material.dialog.MaterialAlertDialogBuilder

/**
 * Every question the app asks goes through [Dialogs.impl]. Instrumented tests replace it with a scripted one, so no test waits for a human and no screen opens a
 * dialog by itself. The real one builds Material dialogs; their button callbacks run on the UI thread and belong to the dialog's own window.
 */
interface DialogsImpl {
    fun confirm(ctx: Context, title: String, message: String, onYes: () -> Unit)
    fun message(ctx: Context, title: String, message: String)
    fun prompt(ctx: Context, title: String, hint: String, initial: String = "", password: Boolean = false, multiline: Boolean = false, onText: (String) -> Unit)
    fun choose(ctx: Context, title: String, message: String, items: List<String>, onPick: (Int) -> Unit)
    fun folder(ctx: Context, title: String, note: String, initial: String, onOk: (String, Boolean) -> Unit)
    fun crypt(ctx: Context, encrypt: Boolean, name: String, count: Int, onOk: (String, Boolean) -> Unit)
}

object Dialogs : DialogsImpl {
    var impl: DialogsImpl = Real
    override fun confirm(ctx: Context, title: String, message: String, onYes: () -> Unit) = impl.confirm(ctx, title, message, onYes)
    override fun message(ctx: Context, title: String, message: String) = impl.message(ctx, title, message)
    override fun prompt(ctx: Context, title: String, hint: String, initial: String, password: Boolean, multiline: Boolean, onText: (String) -> Unit) = impl.prompt(ctx, title, hint, initial, password, multiline, onText)
    override fun choose(ctx: Context, title: String, message: String, items: List<String>, onPick: (Int) -> Unit) = impl.choose(ctx, title, message, items, onPick)
    override fun folder(ctx: Context, title: String, note: String, initial: String, onOk: (String, Boolean) -> Unit) = impl.folder(ctx, title, note, initial, onOk)
    override fun crypt(ctx: Context, encrypt: Boolean, name: String, count: Int, onOk: (String, Boolean) -> Unit) = impl.crypt(ctx, encrypt, name, count, onOk)

    const val MIN_PASSPHRASE = 12

    /** The rules of the passphrase boxes (same as the desktop face): returns the problem in words, or "" if fine. */
    fun passphraseProblem(encrypt: Boolean, pw: String, pw2: String): String = when {
        encrypt && pw != pw2 -> "the two passphrases differ"
        encrypt && pw.length < MIN_PASSPHRASE -> "the passphrase needs at least $MIN_PASSPHRASE characters"
        !encrypt && pw.isEmpty() -> "enter the passphrase"
        else -> ""
    }

    private object Real : DialogsImpl {
        private fun box(ctx: Context, vararg views: android.view.View) = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            val p = (20 * ctx.resources.displayMetrics.density).toInt()
            setPadding(p, p / 2, p, 0)
            views.forEach { addView(it, LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)) }
        }

        override fun confirm(ctx: Context, title: String, message: String, onYes: () -> Unit) {
            MaterialAlertDialogBuilder(ctx).setTitle(title).setMessage(message).setNegativeButton("No", null).setPositiveButton("Yes") { _, _ -> onYes() }.show()
        }

        override fun message(ctx: Context, title: String, message: String) {
            MaterialAlertDialogBuilder(ctx).setTitle(title).setMessage(message).setPositiveButton("OK", null).show()
        }

        override fun prompt(ctx: Context, title: String, hint: String, initial: String, password: Boolean, multiline: Boolean, onText: (String) -> Unit) {
            val e = EditText(ctx).apply {
                setHint(hint); setText(initial)
                inputType = when { password -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD; multiline -> InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE; else -> InputType.TYPE_CLASS_TEXT }
            }
            MaterialAlertDialogBuilder(ctx).setTitle(title).setView(box(ctx, e)).setNegativeButton("Cancel", null).setPositiveButton("OK") { _, _ -> onText(e.text.toString()) }.show()
        }

        override fun choose(ctx: Context, title: String, message: String, items: List<String>, onPick: (Int) -> Unit) {
            MaterialAlertDialogBuilder(ctx).setTitle(title).setMessage(message).setItems(items.toTypedArray()) { _, i -> onPick(i) }.setNegativeButton("Cancel", null).show()
        }

        override fun folder(ctx: Context, title: String, note: String, initial: String, onOk: (String, Boolean) -> Unit) {
            val e = EditText(ctx).apply { setHint("Save where"); setText(initial) }
            val c = CheckBox(ctx).apply { text = "create the folder if it does not exist" }
            MaterialAlertDialogBuilder(ctx).setTitle(title).setMessage(note).setView(box(ctx, e, c)).setNegativeButton("Cancel", null)
                .setPositiveButton("OK") { _, _ -> onOk(e.text.toString().trim(), c.isChecked) }.show()
        }

        override fun crypt(ctx: Context, encrypt: Boolean, name: String, count: Int, onOk: (String, Boolean) -> Unit) {
            val pw = EditText(ctx).apply { hint = "Passphrase"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
            val pw2 = EditText(ctx).apply { hint = "Repeat passphrase"; inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD }
            val rm = CheckBox(ctx).apply { text = "remove the plain copies after a verified round trip" }
            val views = if (encrypt) arrayOf(pw, pw2, rm) else arrayOf(pw)
            val msg = if (encrypt) "“$name”: $count file(s) become <name>.ptenc (AES-256-GCM, a fresh key per file, wrapped by your passphrase). Nobody can recover them without it: there is no reset. Minimum $MIN_PASSPHRASE characters."
            else "“$name”: $count encrypted file(s) are restored beside their .ptenc. A wrong passphrase changes nothing."
            val d = MaterialAlertDialogBuilder(ctx).setTitle(if (encrypt) "Encrypt seed" else "Decrypt seed").setMessage(msg).setView(box(ctx, *views))
                .setNegativeButton("Cancel", null).setPositiveButton(if (encrypt) "Encrypt" else "Decrypt", null).create()
            d.setOnShowListener {
                d.getButton(android.app.AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    val p = passphraseProblem(encrypt, pw.text.toString(), pw2.text.toString())
                    if (p.isNotEmpty()) pw.error = p else { onOk(pw.text.toString(), encrypt && rm.isChecked); d.dismiss() }
                }
            }
            d.show()
        }
    }
}
