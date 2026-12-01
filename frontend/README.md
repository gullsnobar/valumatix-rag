# PolicyDesk RAG frontend

Use Node.js 20.19+, 22.13+, or 24+ and npm. From this folder, run:

```sh
npm install
npm run dev
```

Open `http://localhost:5173`. In development, `.env.development` points the frontend at the FastAPI service on `http://127.0.0.1:8000`. To use another API origin, create `.env.development.local` with your own `VITE_API_URL`. The API must allow the frontend origin through CORS. Configure JWT and the database on the API server.

Sign up or sign in, upload a document, then ask a question. Citation buttons open the matching passages. Each response also has an expandable list of all retrieved passages.

```sh
npm run lint
VITE_API_URL=https://your-api.example.com npm run build
```

A production build requires `VITE_API_URL` and fails with a clear message without it. The build is written to `dist/`. A static host should serve `index.html` for client-side routes such as `/documents` and `/insights`; `vercel.json` does this on Vercel.

The build writes a Content-Security-Policy meta tag into `index.html` that only allows calls to the `VITE_API_URL` origin. On Vercel, `vercel.json` sends the same policy as a header. Its `connect-src` must list the API origin, and the build fails with a message naming the origin to add if it does not. A local API on `localhost` or `127.0.0.1` needs no change.
