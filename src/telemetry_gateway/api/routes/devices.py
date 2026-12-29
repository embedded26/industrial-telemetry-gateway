from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.db.session import get_db
from telemetry_gateway.schemas import DeviceCreate, DeviceOut, DeviceUpdate, TagCreate, TagOut

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


def _get_device(db: Session, device_id: int) -> Device:
    device = db.get(Device, device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "device not found")
    return device


@router.get("", response_model=list[DeviceOut])
def list_devices(db: Session = Depends(get_db)):
    return db.scalars(select(Device).order_by(Device.id)).all()


@router.post("", response_model=DeviceOut, status_code=status.HTTP_201_CREATED)
def create_device(body: DeviceCreate, db: Session = Depends(get_db)):
    device = Device(**body.model_dump())
    db.add(device)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "device name already exists") from None
    db.refresh(device)
    return device


@router.get("/{device_id}", response_model=DeviceOut)
def get_device(device_id: int, db: Session = Depends(get_db)):
    return _get_device(db, device_id)


@router.patch("/{device_id}", response_model=DeviceOut)
def update_device(device_id: int, body: DeviceUpdate, db: Session = Depends(get_db)):
    device = _get_device(db, device_id)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(device, key, value)
    if not device.enabled:
        device.online = False  # nobody polls it any more
    db.commit()
    db.refresh(device)
    return device


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_device(device_id: int, db: Session = Depends(get_db)):
    db.delete(_get_device(db, device_id))
    db.commit()


@router.get("/{device_id}/tags", response_model=list[TagOut])
def list_tags(device_id: int, db: Session = Depends(get_db)):
    return _get_device(db, device_id).tags


@router.post("/{device_id}/tags", response_model=TagOut, status_code=status.HTTP_201_CREATED)
def create_tag(device_id: int, body: TagCreate, db: Session = Depends(get_db)):
    _get_device(db, device_id)
    tag = Tag(device_id=device_id, **body.model_dump())
    db.add(tag)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "tag name already exists on device") from None
    db.refresh(tag)
    return tag
