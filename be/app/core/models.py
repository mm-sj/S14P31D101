from sqlmodel import SQLModel, Field
from typing import Optional
from datetime import datetime


class ObjectBase(SQLModel):
    name: str
    class_id: int
    home_x: float
    home_y: float
    home_z: float
    displacement_threshold: float = 0.1
    protected: bool = False
    fragile: bool = False
    temporary: bool = False
    heavy: bool = False


class Object(ObjectBase, table=True):
    __tablename__ = "objects"

    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=datetime.utcnow)


class ObjectCreate(ObjectBase):
    pass


class ObjectUpdate(SQLModel):
    name: Optional[str] = None
    home_x: Optional[float] = None
    home_y: Optional[float] = None
    home_z: Optional[float] = None
    displacement_threshold: Optional[float] = None
    protected: Optional[bool] = None
    fragile: Optional[bool] = None
    temporary: Optional[bool] = None
    heavy: Optional[bool] = None

class History(SQLModel, table=True):
    __tablename__ = "history"

    id: Optional[int] = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    action: str
    target: Optional[str] = None
    arm: Optional[str] = None
    status: str  # "success" | "failed" | "cancelled"
    error_code: Optional[int] = None
    error_message: Optional[str] = None
    task_id: Optional[str] = None

class ObjectModePosition(SQLModel, table=True):
    __tablename__ = "object_mode_positions"

    id: Optional[int] = Field(default=None, primary_key=True)
    object_id: int = Field(foreign_key="objects.id")
    mode: str  # e.g., "focus", "dinner", "movie", etc. (무한 확장 가능)
    home_x: float
    home_y: float
    home_z: float
    created_at: datetime = Field(default_factory=datetime.utcnow)

class PostureHistory(SQLModel, table=True):
    __tablename__ = "posture_history"

    id: Optional[int] = Field(default=None, primary_key=True)
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    main_status: str
    main_mode: str
    pitch_deg: Optional[float] = None
    cva_mp_mean_deg: Optional[float] = None
    lean_deg: Optional[float] = None
    delta_pitch: Optional[float] = None
    delta_cva: Optional[float] = None
    calibrated: bool = False
    is_drowsy: Optional[bool] = None
    ear_value: Optional[float] = None