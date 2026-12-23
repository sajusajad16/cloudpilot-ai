import shutil
import tempfile
from pathlib import Path
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from engine.calculator import run_calculations

app = FastAPI(title="CloudPilot AI API", version="0.1.0")

# Allow local frontend dev servers to call this API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health_check():
    return {"status": "ok", "service": "cloudpilot-ai"}


@app.get("/report/sample")
def get_sample_report():
    return run_calculations(Path("data"))


@app.post("/report/upload")
async def upload_and_calculate(
    aws_billing: UploadFile = File(...),
    ai_usage: UploadFile = File(...),
    app_usage: UploadFile = File(...),
    customer_revenue: UploadFile = File(...),
):
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        files = {
            "aws_billing.csv": aws_billing,
            "ai_usage.csv": ai_usage,
            "app_usage.csv": app_usage,
            "customer_revenue.csv": customer_revenue,
        }
        try:
            for filename, upload in files.items():
                with (tmp_path / filename).open("wb") as buffer:
                    shutil.copyfileobj(upload.file, buffer)
            return run_calculations(tmp_path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))
