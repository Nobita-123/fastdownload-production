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
