package com.ptolemy.ptorrent

import android.app.Application
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import com.ptolemy.ptorrent.data.Prefs
import com.ptolemy.ptorrent.data.Repo

class App : Application() {
    override fun onCreate() {
        super.onCreate()
        Prefs.init(this)
        if (Prefs.configured) Repo.configure(Prefs.base, Prefs.token)
        // the daemon stream runs only while the app is on screen: it stops cleanly when the app goes to the background
        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) = Repo.resume()
            override fun onStop(owner: LifecycleOwner) = Repo.pauseNow()
        })
    }
}
