# Clip Factory — web UI

Next.js (static export) + React + Tailwind. In production the build output is served by the FastAPI backend from `../backend/static`,
so there is a single process and no CORS.

```bash
npm install
NEXT_PUBLIC_API_BASE=http://localhost:8000 npm run dev     # hot reload on :3000 (backend must be running)
npm run typecheck
npm run build                                              # → out/
rm -rf ../backend/static && cp -r out ../backend/static    # deploy
```

Pages use query-string routes (`/campaign/?id=1`, `/clip/?id=1`) because a static export has no dynamic server routes.
No API keys are ever used in this code; all provider calls happen in the backend.
