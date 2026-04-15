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