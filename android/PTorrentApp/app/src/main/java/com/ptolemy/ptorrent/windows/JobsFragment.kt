package com.ptolemy.ptorrent.windows

import android.os.Bundle
import android.view.LayoutInflater
import android.view.Menu
import android.view.MenuItem
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.PopupMenu
import android.widget.TextView
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.view.ActionMode
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.floatingactionbutton.FloatingActionButton
import com.google.android.material.textfield.TextInputEditText
import com.google.android.material.textfield.TextInputLayout
import com.ptolemy.ptorrent.R
import com.ptolemy.ptorrent.data.Repo
import com.ptolemy.ptorrent.logic.*
import com.ptolemy.ptorrent.ui.*
import org.json.JSONObject

/** One row of the list: the job, its files status and whether it is selected. A data class: an unchanged row is not redrawn. */
data class JobRow(val job: Job, val dlKey: String, val selected: Boolean, val problem: Boolean)

/**
 * Jobs: filter chips, search, then a card per job (LibreTorrent's pattern: pause/resume button, name, linear progress, status lines, an error card inside the card),
 * tinted as the web page tints a row. Tap opens the job's own card; long-press selects (contextual bar). The list is its own RecyclerView in a bounded box.
 */
private var wizardAsked = false

class JobsFragment : PFragment() {
    override val title get() = "Jobs"
    private var filter = JOB_FILTERS[0]
    private var query = ""
    private val selected = linkedSetOf<String>()
    private var actionMode: ActionMode? = null
    private lateinit var recycler: RecyclerView
    private lateinit var adapter: CardAdapter<JobRow>
    private lateinit var empty: TextView
    private lateinit var count: TextView
    var rows: List<JobRow> = emptyList()
        private set

    private val openFile = registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
        if (uri == null) return@registerForActivityResult
        val text = try { requireContext().contentResolver.openInputStream(uri)!!.bufferedReader().use { it.readText() } } catch (e: Exception) { say("could not read the file: ${e.message}", true); return@registerForActivityResult }
        val doc = try { JSONObject(text) } catch (e: Exception) { say("that file is not JSON: ${e.message}", true); return@registerForActivityResult }
        act("add", "added ${doc.str("name", "the file")} (not started)") { it.rpc("add", jsonOf("ptorrent" to doc, "start" to false)) }
    }

    override fun onCreateView(inflater: LayoutInflater, container: ViewGroup?, state: Bundle?): View {
        val ctx = requireContext()
        val root = FrameLayout(ctx)
        val col = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
        val search = TextInputLayout(ctx).apply {
            hint = "Filter by name"; boxBackgroundMode = TextInputLayout.BOX_BACKGROUND_OUTLINE
            addView(TextInputEditText(ctx).apply { id = R.id.search; setSingleLine(); addTextChangedListener(object : android.text.TextWatcher {
                override fun afterTextChanged(s: android.text.Editable?) { query = s.toString(); redraw() }
                override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
                override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            }) })
        }
        col.addView(search, LinearLayout.LayoutParams(-1, -2).also { it.setMargins(ctx.dp(8), ctx.dp(4), ctx.dp(8), 0) })
        val chips = ChipGroup(ctx).apply { id = R.id.chips; isSingleSelection = true; isSelectionRequired = true; setPadding(ctx.dp(8), 0, ctx.dp(8), 0) }
        JOB_FILTERS.forEachIndexed { i, f ->
            chips.addView(Chip(ctx).apply { text = f.label; isCheckable = true; id = View.generateViewId(); tag = f; isChecked = i == 0 })
        }
        chips.setOnCheckedStateChangeListener { g, ids -> ids.firstOrNull()?.let { filter = g.findViewById<Chip>(it).tag as JobFilter; redraw() } }
        col.addView(HorizontalScrollView(ctx).apply { isHorizontalScrollBarEnabled = false; addView(chips) })
        count = TextView(ctx).apply { setPadding(ctx.dp(16), 0, ctx.dp(16), 0); setTextAppearance(com.google.android.material.R.style.TextAppearance_Material3_LabelSmall) }
        col.addView(count)
        adapter = CardAdapter({ it.job.id }, ::bind)
        recycler = ctx.recycler(adapter).apply { setPadding(0, ctx.dp(4), 0, ctx.dp(88)) }
        col.addView(recycler, LinearLayout.LayoutParams(-1, 0, 1f))                       // bounded: 0dp + weight, its own scroll container
        root.addView(col, FrameLayout.LayoutParams(-1, -1))
        empty = TextView(ctx).apply { gravity = android.view.Gravity.CENTER; setPadding(ctx.dp(24), ctx.dp(24), ctx.dp(24), ctx.dp(24)); visibility = View.GONE }
        root.addView(empty, FrameLayout.LayoutParams(-1, -1))
        val fab = FloatingActionButton(ctx).apply { setImageResource(R.drawable.ic_add); contentDescription = "Add a .ptorrent as a job"; setOnClickListener { openFile.launch(arrayOf("*/*")) } }
        root.addView(fab, FrameLayout.LayoutParams(-2, -2, android.view.Gravity.BOTTOM or android.view.Gravity.END).also { it.setMargins(0, 0, ctx.dp(16), ctx.dp(16)) })
        return root
    }

    override fun onViewCreated(view: View, savedInstanceState: Bundle?) {
        if (!wizardAsked) load { val info = Repo.requireDaemon().get("/api/wizard_api"); wizardAsked = true; if (needsWizard(info)) main.push(WizardFragment().withInfo(info)) }
        collect(Repo.snapshot) { redraw() }
        collect(Repo.downloads) { redraw() }
    }

    private fun redraw() {
        if (!isAdded || view == null) return
        val s = Repo.snapshot.value
        val all = s?.jobs.orEmpty()
        val shown = visibleJobs(all, filter, query)
        selected.retainAll(all.map { it.id }.toSet())
        rows = shown.map { j ->
            val d = JobOps.dl(j.id)
            JobRow(j, d?.toString().orEmpty(), j.id in selected, d != null && d.str("problem").isNotEmpty() && !d.bool("ignored") && !j.running)
        }
        adapter.submitList(rows)
        count.text = "${shown.size} of ${all.size}"
        empty.visibility = if (rows.isEmpty()) View.VISIBLE else View.GONE
        empty.text = when { s == null -> "Connecting to the daemon…"; all.isEmpty() -> "No jobs yet. Tap + to add a .ptorrent file, or build one in Create / edit."; else -> "No job matches." }
        actionMode?.let { m -> if (selected.isEmpty()) m.finish() else m.title = "${selected.size} selected" }
    }

    private fun bind(h: CardHolder, r: JobRow) {
        val j = r.job
        val ctx = h.card.context
        val p = jobProgress(j)
        h.title.text = j.name
        h.line1.text = "${j.status} · ${j.type} · ${sigmaHalf(j).let { if (it == "–") j.tlp else "$it · ${j.tlp}" }}"
        h.line2.visibility = View.VISIBLE
        h.line2.text = p.text
        h.progress.visibility = View.VISIBLE
        h.progress.setProgressCompat((p.frac * 1000).toInt(), false)
        if (j.error.isNotEmpty() && (j.status == "ERROR" || j.status == "BLOCKED")) { h.error.visibility = View.VISIBLE; h.error.text = j.error.replace("PRE-FLIGHT FAILED:", "").trim().lines().first() }
        val tint = if (r.problem) Tint.MISSING else tintOf(j, JobOps.dl(j.id))
        h.card.setCardBackgroundColor(tinted(ctx, tint))
        h.card.isChecked = r.selected
        h.lead.visibility = if (j.running || j.paused || j.status == "QUEUED") View.VISIBLE else View.GONE
        h.lead.setIconResource(if (j.running) R.drawable.ic_pause else R.drawable.ic_play)
        h.lead.contentDescription = if (j.running) "Pause ${j.name}" else if (j.paused) "Resume ${j.name}" else "Start ${j.name}"
        h.lead.setOnClickListener { if (j.running || j.paused) JobOps.pauseResume(j) else JobOps.start(ctx, j) }
        h.card.setOnClickListener { if (selected.isNotEmpty()) toggle(j.id) else open(j) }
        h.card.setOnLongClickListener { if (selected.isEmpty()) startSelecting(j.id) else toggle(j.id); true }
    }

    fun open(j: Job) { main.push(JobDetailFragment.of(j.id)) }

    private fun toggle(id: String) { if (!selected.add(id)) selected.remove(id); redraw() }

    private fun startSelecting(id: String) {
        selected.add(id)
        actionMode = main.startSupportActionMode(object : ActionMode.Callback {
            override fun onCreateActionMode(m: ActionMode, menu: Menu): Boolean { m.title = "${selected.size} selected"; menu.add(0, 1, 0, "Resume"); menu.add(0, 2, 1, "Pause"); menu.add(0, 3, 2, "Remove"); menu.add(0, 4, 3, "Select all"); return true }
            override fun onPrepareActionMode(m: ActionMode, menu: Menu) = false
            override fun onActionItemClicked(m: ActionMode, item: MenuItem): Boolean {
                val jobs = selectedJobs()
                when (item.itemId) {
                    1 -> { val p = jobs.filter { it.paused }; Repo.act("resume", "resumed ${p.size}") { d -> p.forEach { d.rpc("resume", jsonOf("job_id" to it.id)) } } }
                    2 -> { val r = jobs.filter { it.running }; Repo.act("pause", "paused ${r.size}") { d -> r.forEach { d.rpc("pause", jsonOf("job_id" to it.id)) } } }
                    3 -> com.ptolemy.ptorrent.ui.Dialogs.confirm(requireContext(), "Remove from queue", "Remove ${jobs.size} job(s) from the queue?\n\nNo file on disk is touched.") { jobs.forEach { JobOps.remove(requireContext(), it, ask = false) } }
                    4 -> { selected.addAll(rows.map { it.job.id }); redraw(); return true }
                }
                m.finish(); return true
            }
            override fun onDestroyActionMode(m: ActionMode) { selected.clear(); actionMode = null; redraw() }
        })
        redraw()
    }

    fun selectedJobs(): List<Job> = Repo.snapshot.value?.jobs.orEmpty().filter { it.id in selected }

    /** The long-press menu of one job (kept for a single job outside selection mode, and for tests). */
    fun menuFor(anchor: View, j: Job) {
        val pm = PopupMenu(requireContext(), anchor)
        jobActions(j, JobOps.dl(j.id)).forEachIndexed { i, (label, on) -> pm.menu.add(0, i, i, label).isEnabled = on }
        pm.setOnMenuItemClickListener { JobOps.run(requireContext(), it.title.toString(), j); true }
        pm.show()
    }

    override fun onDestroyView() { actionMode?.finish(); actionMode = null; super.onDestroyView() }
}
