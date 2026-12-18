from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models import AnalysisRun, AnalysisRunModel, ModelVersion
from app.schemas.model_versions import AnalysisRunModelManifestCreate

router = APIRouter(prefix="/analysis-runs", tags=["model provenance"])


def _model_version_dict(row: ModelVersion) -> dict:
    return {
        "id": str(row.id),
        "model_key": row.model_key,
        "model_name": row.model_name,
        "model_version": row.model_version,
        "task": row.task,
        "framework": row.framework,
        "weights_filename": row.weights_filename,
        "weights_sha256": row.weights_sha256,
        "source_code_revision": row.source_code_revision,
        "class_catalog": row.class_catalog,
        "active": row.active,
    }


@router.post("/{run_id}/model-manifest")
def attach_model_manifest(
    run_id: UUID,
    payload: AnalysisRunModelManifestCreate,
    db: Session = Depends(get_db),
):
    """Register immutable model versions and associate them with one analysis run."""
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Analysis run not found.")

    attached = []
    try:
        for item in payload.models:
            values = item.model_dump(exclude={"model_role", "inference_config"})
            model = db.scalar(select(ModelVersion).where(
                ModelVersion.model_key == item.model_key,
                ModelVersion.model_version == item.model_version,
            ))
            if model is None:
                model = ModelVersion(
                    **values,
                    inference_config={},
                    active=True,
                )
                db.add(model)
                db.flush()
            else:
                immutable_fields = (
                    "model_name", "task", "framework", "weights_filename",
                    "weights_sha256", "source_code_revision", "class_catalog",
                )
                mismatches = [
                    name for name in immutable_fields
                    if getattr(model, name) != values.get(name)
                ]
                if mismatches:
                    raise HTTPException(
                        status_code=409,
                        detail=(
                            f"Model version {item.model_key}/{item.model_version} "
                            f"already exists with different metadata: {mismatches}."
                        ),
                    )

            link = db.get(AnalysisRunModel, (run.id, model.id, item.model_role))
            if link is None:
                link = AnalysisRunModel(
                    analysis_run_id=run.id,
                    model_version_id=model.id,
                    model_role=item.model_role,
                    settings_snapshot=item.inference_config,
                )
                db.add(link)
            else:
                link.settings_snapshot = item.inference_config

            attached.append({
                **_model_version_dict(model),
                "model_role": item.model_role,
                "settings_snapshot": item.inference_config,
            })

        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    return {
        "analysis_run_id": str(run.id),
        "models_attached": len(attached),
        "items": attached,
    }
