# Border Surveillance — Cloudinary storage integration

This is a **patch ZIP**, not a replacement for the entire repository. Extract it at the repository root and allow it to overwrite the matching files.

The ZIP contains only changed/new files under `backend/` and `border-ai-engine/`. No frontend changes are required: the existing media and calibration API URLs are retained.

## What changes

- Dashboard source-video uploads are stored as private/authenticated Cloudinary video assets.
- Camera calibration images are stored as private/authenticated Cloudinary image assets.
- The GPU worker downloads dashboard-uploaded source videos through the existing authenticated FastAPI worker endpoint. FastAPI streams the private Cloudinary asset to the worker.
- The GPU worker uploads generated output videos, snapshots, evidence images, and small downloadable reports to Cloudinary as authenticated assets, then registers only metadata and the Cloudinary public ID in Neon.
- The existing FastAPI media endpoints stream the authenticated Cloudinary assets after the request has passed the application's authentication checks. The Cloudinary URL is generated server-side and is not sent to the browser.
- Existing legacy `upload_volume` / local media records continue to use the previous local-file path code.

PostgreSQL stores metadata and identifiers only. It does not store video or image bytes.

## 1. Apply the patch

From the repository root, extract the ZIP so the paths land in these locations:

- `backend/app/core/cloudinary_storage.py`
- `backend/app/api/v1/endpoints/uploads.py`
- `backend/app/api/v1/endpoints/cameras.py`
- `backend/app/api/v1/endpoints/media.py`
- `backend/app/api/v1/endpoints/worker.py`
- `backend/requirements.txt`
- `border-ai-engine/cloudinary_storage.py`
- `border-ai-engine/database_sync.py`
- `border-ai-engine/requirements-cloudinary.txt`

Do not replace the repository-root `.env` file. Do not overwrite the frontend.

## 2. Local backend environment

Add these variables to the existing repository-root `.env` (keep all other variables):

```env
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_dedicated_api_key
CLOUDINARY_API_SECRET=your_dedicated_api_secret
```

`CLOUDINARY_UPLOAD_FOLDER` is optional. If set, use `border-surveillance`.

Keep the Cloudinary API secret private. It must not be placed in Vercel variables, frontend source, Git, or client-side JavaScript.

## 3. Backend deployment environment (Render)

Add the same three `CLOUDINARY_*` variables to the Render backend service's Environment page. Add `CLOUDINARY_UPLOAD_FOLDER=border-surveillance` only if you want to set the optional folder explicitly.

The updated `backend/requirements.txt` installs the Cloudinary SDK and `requests` during the next backend build/deploy.

Keep the backend's existing variables too, including `DATABASE_URL`, `DATABASE_MIGRATION_URL`, `DB_TARGET=host`, authentication settings, `API_CORS_ORIGINS`, and `API_INTERNAL_KEY`. Do not replace them with this guide's values.

## 4. GPU worker environment

The AI engine uploads generated outputs directly to Cloudinary. Therefore, the trusted machine that runs `border-ai-engine` also needs the same three Cloudinary variables in the **repository-root `.env` on that machine**.

Install the additional worker dependency in the same Python environment used to run the engine:

```powershell
python -m pip install -r border-ai-engine/requirements-cloudinary.txt
```

The GPU worker still needs its existing `API_INTERNAL_KEY` and `BORDER_API_BASE_URL` configuration to communicate with the backend. Do not remove or rotate the internal API key as part of this change.

Because the current dedicated Cloudinary key has the `Master Admin` role, treat its secret as a high-privilege credential. Only place it on trusted developer/worker machines and the backend service. If you later want the Cloudinary secret to exist only on Render, the worker upload path can be changed to send files through a dedicated backend upload endpoint instead.

## 5. Database migrations

No new Alembic migration is required for this change. The current Neon schema already has `storage_provider`, `storage_key`, and `metadata_json` on the relevant media tables.

The Neon database in this project was already migrated through revision `0004_camera_calibration_assets`. Do not reset the database or rerun the migrations just for Cloudinary.

## 6. Deployment sequence

1. Apply the patch files.
2. Add Cloudinary variables to Render.
3. Deploy/rebuild the Render backend so the new dependencies are installed.
4. Add the same Cloudinary variables to the trusted GPU worker machine's repository-root `.env` and install `requirements-cloudinary.txt`.
5. Restart the GPU worker.
6. Keep the existing Vercel frontend deployment. Its media API paths have not changed; the existing Vercel-to-Render API routing must point to the Render backend.
7. Test in this order: create a camera and calibration image; upload a short demo video; confirm the source asset appears in Cloudinary as authenticated; let the worker claim and process it; confirm the annotated output/evidence assets appear; preview the output from the dashboard.

## 7. Security and storage notes

- Uploaded files use Cloudinary's `authenticated` delivery type, not public `upload` delivery.
- Browser media requests continue through authenticated FastAPI endpoints. The browser does not receive Cloudinary API credentials or direct signed delivery URLs.
- Never commit `.env` files or paste API secrets into chat/issues/screenshots.
- Use non-sensitive test/demo footage unless your team is authorized to upload real surveillance footage to a third-party service.
- Monitor Cloudinary storage, bandwidth, and transformation credits in its dashboard. Short clips use less storage than long recordings, but repeated video playback also consumes delivery bandwidth.
