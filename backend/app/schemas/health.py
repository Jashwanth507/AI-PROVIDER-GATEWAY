from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str


class DatabaseHealthResponse(BaseModel):
    status: str
    database: str


class ComponentHealthOut(BaseModel):
    status: str


class CircuitBreakersHealthOut(BaseModel):
    status: str
    providers: int
    open: int
    half_open: int


class ReadinessResponse(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    timestamp: str
    components: dict[str, ComponentHealthOut | CircuitBreakersHealthOut]
