# Branch `ptorrent-android`: the PTorrent app for Android, rewritten as a daemon client

One branch per face and per OS. This branch (from `web-api`, with the daemon boot-crash fix 35247af) holds the **Android face**: `android/PTorrentApp`. The old `android/PtolemySeeder` (Kotlin + Chaquopy, the Python engine inside the phone) stays in the tree untouched and is superseded; Chaquopy is proprietary and blocked F-Droid (TODO §7.4), and the new app has no Python in it.

**What it is.** A window onto `ptorrentd`, the same API the web page and the Linux PyQt6 face use (JSON-RPC at `/api/rpc`, plain JSON at `/api/<name>`, server-sent events at `/api/events`, `X-PTorrent-Token`). Every window of the web page's map is here as a native screen: Jobs, Seeding, Phonebook, Custody, Requests, Friends (+ chat), Users (ORCID, identity, devices, 2FA), Profile, Create / edit (with the Sanitize step), Settings, Log, Help, plus Connect (QR enrolment) and the setup wizard.

**Cards.** Each window is a root card; a detail (a job, an artifact, a request, a chat) is pushed on top with `FragmentManager`'s back stack and the toolbar arrow / system Back returns. Choosing a window in the menu starts a fresh stack. Job cards follow LibreTorrent's pattern (pause/resume button, name, linear progress, status lines, an error card inside the card) and its details screen (toolbar back arrow + scrollable tabs over a pager).

**Connecting.** Scan the QR code a trusted device shows (Users ▸ New device QR): the phone enrols as kind `phone`, waits for approval, and keeps its OWN credential (encrypted). Or type the daemon's address and token. A phone reaches the computer's daemon over Tailscale (turn on "Also listen on the Tailscale address" first).

**Rules (Cody, 2026-12-12).**
- **Graceful stopping.** Reads that fill a view run in the view's scope and are cancelled with it (the socket is disconnected); what the user asked for runs on the app scope and answers as a message, never into a dead view; the event stream runs only while the app is on screen and `Repo.pause()` joins it. Tested: `LifecycleTest`, `DaemonTest` (cancel stops a blocked call at once; cancelling the stream disconnects the reader).
- **Scrollbars (Yoga-nes-viewport).** Every list is its own bounded `RecyclerView` (0dp + weight), every form its own bounded `NestedScrollView`; none inside another; all inflated from XML (`android:scrollbars="vertical"`, `fadeScrollbars=false`). A scrollbar switched on in code has no drawable and crashes the first draw (found 2026-12-12). `ScrollTest` runs clamp / flush / thumb / sweep on the real views.
- Python first, then C: the daemon this app talks to is the Python reference; the C daemon will serve the same API.
- No .NET, ever. Mozilla user agent on every request. Secrets are write-only.

**Build and test.** JDK 17+, Android SDK (AGP 8.7.3, Gradle 8.9, Kotlin 2.0.21, compileSdk 35, minSdk 26).

    cd android/PTorrentApp && ./gradlew assembleDebug                       # app/build/outputs/apk/debug/app-debug.apk
    bash android/scripts/run_android_tests.sh                               # unit tests + instrumented tests on the EMULATOR at two screen sizes

The script starts a throwaway daemon (`android/tools/test_daemon.py`, a temporary engine, a random token) and refuses to run on a real phone. The emulator reaches the host's loopback at `10.0.2.2`.

**Status (2026-12-13), release 0.5.0 (testing).** Built and tested on the emulator at two screen sizes (39 unit + 51 instrumented tests): all windows, QR enrolment against a real daemon, 4 themes. The version is 0.5.0 on purpose: it was 10.0.0-dev and was lowered at Cody's direction to show the app is still in its testing phase. The release APK is a DEBUG-signed build (`com.ptolemy.ptorrent.debug`); there is no release signing yet. Not built: see `TODO.md` ▸ "Android (ptorrent-android)".
