package com.ptolemy.ptorrent.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.DiffUtil
import androidx.recyclerview.widget.ListAdapter
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.button.MaterialButton
import com.google.android.material.card.MaterialCardView
import com.google.android.material.progressindicator.LinearProgressIndicator
import com.ptolemy.ptorrent.R

class CardHolder(v: View) : RecyclerView.ViewHolder(v) {
    val card: MaterialCardView = v.findViewById(R.id.card)
    val lead: MaterialButton = v.findViewById(R.id.lead)
    val title: TextView = v.findViewById(R.id.title)
    val line1: TextView = v.findViewById(R.id.line1)
    val line2: TextView = v.findViewById(R.id.line2)
    val progress: LinearProgressIndicator = v.findViewById(R.id.progress)
    val error: TextView = v.findViewById(R.id.error)

    /** Reset what a recycled card may still carry from its previous row. */
    fun clear() {
        lead.visibility = View.GONE; progress.visibility = View.GONE; line2.visibility = View.GONE; error.visibility = View.GONE
        card.isChecked = false; card.setOnClickListener(null); card.setOnLongClickListener(null); lead.setOnClickListener(null)
    }
}

/**
 * One adapter for every list of cards in the app (jobs, artifacts, entries, requests, friends…). T is a data class: equal rows are not redrawn, and the list
 * diffs by [key]. Each window's list is its own RecyclerView in its own bounded box, so its scrollbar is the RecyclerView's own (Yoga-nes-viewport §6).
 */
class CardAdapter<T : Any>(
    key: (T) -> Any,
    private val bind: (CardHolder, T) -> Unit,
) : ListAdapter<T, CardHolder>(Diff(key)) {
    private class Diff<T : Any>(val key: (T) -> Any) : DiffUtil.ItemCallback<T>() {
        override fun areItemsTheSame(a: T, b: T) = key(a) == key(b)
        override fun areContentsTheSame(a: T, b: T) = a == b
    }
    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int) = CardHolder(LayoutInflater.from(parent.context).inflate(R.layout.item_card, parent, false))
    override fun onBindViewHolder(h: CardHolder, position: Int) { h.clear(); bind(h, getItem(position)) }
}
