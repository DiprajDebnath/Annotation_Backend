from fastapi import APIRouter

from app.api.v1 import auth, export, projects, sentences, submissions, users, voting

api_v1_router = APIRouter()
api_v1_router.include_router(auth.router)
api_v1_router.include_router(users.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(sentences.router)
api_v1_router.include_router(submissions.router)
api_v1_router.include_router(export.router)
api_v1_router.include_router(voting.router)
