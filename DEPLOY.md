# Deploying HP Anywhere (Firebase Hosting / Cloud Run / Render / Cloudflare Tunnel)

## Important Technical Note on Firebase
- **Firebase Hosting alone** only serves static HTML/CSS/JS files — it cannot run Python (`yt-dlp`) or `ffmpeg`.
- **Firebase Hosting rewrites** also cap proxied downloads at **32 MB**, which can truncate 4K MP4 clips.
- Because of that, the best setup is:
  1. **All-in-One Container** on **Google Cloud Run**, **Render**, or **Railway** (serves both the website and the 4K/MP3 backend with no 32 MB download limit), **OR**
  2. **Firebase Hosting (Frontend)** + **Google Cloud Run (Backend)** with `static/config.js` pointing `API_BASE` directly to your Cloud Run URL so large MP4 downloads stream straight from Cloud Run.

---

## Option 1: Firebase Hosting + Google Cloud Run (Recommended Google Stack)
1. Install Google Cloud CLI (`gcloud`) and log in (`gcloud auth login`).
2. Deploy the backend container from this folder (`d:\Youtube Cliping`):
   ```bash
   gcloud run deploy hp-clipper \
     --source . \
     --region us-central1 \
     --allow-unauthenticated \
     --memory 2Gi \
     --cpu 2 \
     --timeout 600
   ```
3. Copy the Cloud Run URL printed by `gcloud` (e.g. `https://hp-clipper-xxxxx-uc.a.run.app`) and paste it into `static/config.js`:
   ```js
   window.HP_CONFIG = {
     API_BASE: "https://hp-clipper-xxxxx-uc.a.run.app",
   };
   ```
4. Deploy the frontend to Firebase Hosting (you already have `firebase` CLI installed):
   ```bash
   firebase login
   firebase init hosting   # choose existing or new project, keep public as ".", do NOT overwrite firebase.json or static/index.html
   firebase deploy --only hosting
   ```
   Your site will be live globally at `https://<your-project>.web.app`!

---

## Option 2: One-Click Docker Host on Render or Railway (Easiest)
1. Push this folder to a GitHub repository.
2. On **Render** (New → Blueprint or Web Service → Docker) or **Railway** (Deploy from GitHub Repo), connect the repo — `Dockerfile` and `render.yaml` are already configured.
3. Leave `static/config.js` `API_BASE: ""` empty — Render/Railway will serve both the UI and backend at one URL (`https://your-app.onrender.com`), with custom domain support.

---

## Note About YouTube on Cloud Servers (Bot Protection)
Cloud/datacenter IPs (Google Cloud, AWS, Render, Railway) sometimes trigger YouTube's *"Sign in to confirm you're not a bot"* check.
If that happens on your cloud host:
1. Export YouTube cookies to a `cookies.txt` file using a browser extension.
2. Base64-encode it locally:
   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("cookies.txt"))
   ```
3. Set `YTDLP_COOKIES_B64` as a secret environment variable on Cloud Run / Render / Railway. `app.py` automatically loads it for `yt-dlp` while keeping the website itself 100% login-free for visitors.

*(Alternative: If you want zero cloud costs and zero datacenter IP blocks, install `cloudflared` on your PC and point a Cloudflare Tunnel to `http://127.0.0.1:8000` whenever your PC is on.)*
