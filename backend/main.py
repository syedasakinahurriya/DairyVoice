
from fastapi import FastAPI

app = FastAPI(title="DairyVoice API")


@app.get("/")
def home():
    return {
            "message": "Welcome to DairyVoice!",
                    "status": "running"
                        }


                        @app.get("/health")
                        def health():
                            return {"status": "healthy"}
                        