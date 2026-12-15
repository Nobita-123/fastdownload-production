# Deploy FastDownload on Render (free)

The app ships as a Docker image (Python + FFmpeg + prebuilt frontend),
so Render needs no build settings beyond this repo.

## Steps

1. Push this folder to a GitHub repo (e.g. `fastdownload-production`).
2. Go to https://render.com and sign up / log in **with GitHub**.
3. Dashboard → **New** → **Blueprint** → select the repo.
   Render reads `render.yaml` and creates the free web service.
4. Wait for the first deploy, then open the `*.onrender.com` URL it shows.
5. Verify: `<your-url>/api/health` should return `{"status":"ok",...}`.

## Free-tier limits (honest)

- The service sleeps after ~15 minutes idle; first visit after that
  takes ~30-60 seconds to wake.
- Disk is ephemeral: downloaded files and history are wiped on every
  restart/redeploy. Download your file right after it completes.
- 512 MB RAM, shared CPU. Max file size is capped at 500 MB and
  2 concurrent downloads via env vars in `render.yaml`.
- No login/auth: anyone with the URL can use it and spend the free
  bandwidth. Keep the URL private, or add auth before sharing widely.

## Alternative: Koyeb (no card)

1. Sign up at https://www.koyeb.com with GitHub.
2. Create Web Service -> GitHub -> select `fastdownload-production`, branch `main`.
3. Builder: Dockerfile (repo root). Instance: Free. Port: 8000.
4. Health check path: `/api/health`.
5. Deploy; open the `*.koyeb.app` URL Koyeb assigns.

## Alternative: Back4app Containers (no card, current pick)

Koyeb closed free signups after joining Mistral. Back4app Containers
free tier: 0.25 CPU, 256 MB RAM, 100 GB transfer, no credit card.

1. Sign up at https://www.back4app.com (GitHub or email).
2. Containers -> create app -> connect GitHub -> select
   `fastdownload-production` (Dockerfile in repo root).
3. Port: 8000. Env vars: FASTDOWNLOAD_MAX_CONCURRENT=1,
   FASTDOWNLOAD_MAX_FILE_SIZE=209715200 (200 MB, fits 256 MB RAM).
4. Deploy; open the `*.b4a.run` URL.

## YouTube metadata feature

`/api/youtube/info` uses YouTube's official oEmbed endpoint (outbound HTTPS
to www.youtube.com) — no API key, no extra dependency, no Docker change.
YouTube downloading remains blocked. Metadata (oEmbed) = permitted;
own-video originals = YouTube Studio; extraction = unsupported.
After pushing updates, redeploy manually in Back4app (auto-deploy is a
paid feature and stays OFF): app -> Deployments -> Redeploy latest commit.

## Permanent free URL: SnapDeploy (current pick)

Back4app free URL expires 60 minutes after deploy. SnapDeploy free:
no card, permanent `*.containers.snapdeploy.app` URL, 512 MB RAM,
100 container-hours/month, sleeps after 15 min idle (60-90s wake).

1. Sign up at https://snapdeploy.dev/register with GitHub.
2. Deploy -> GitHub -> select `fastdownload-production`, branch main.
   Dockerfile is used as written; port detected from EXPOSE 8000
   (platform sets PORT, app reads it).
3. Size: Small (free). Env: FASTDOWNLOAD_MAX_CONCURRENT=1,
   FASTDOWNLOAD_MAX_FILE_SIZE=524288000.
4. Deploy; open the `*.containers.snapdeploy.app` URL.
