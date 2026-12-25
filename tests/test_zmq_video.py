from io import BytesIO
import time

from PIL import Image
import pytest
import zmq

from mxdc.devices.interfaces import ICamera
from mxdc.devices.video import VideoSrc, ZMQVideo


def make_jpeg(color=(255, 0, 0), size=(64, 48)):
    buf = BytesIO()
    Image.new('RGB', size, color=color).save(buf, format='JPEG')
    return buf.getvalue()


@pytest.fixture
def zmq_pub():
    ctx = zmq.Context.instance()
    pub = ctx.socket(zmq.PUB)
    pub.setsockopt(zmq.LINGER, 0)
    port = pub.bind_to_random_port('tcp://127.0.0.1')
    yield pub, f'tcp://127.0.0.1:{port}'
    pub.close()


def test_zmq_video_single_part_jpeg(zmq_pub):
    pub, address = zmq_pub
    cam = ZMQVideo(address, size=(64, 48), timeout=500)
    try:
        assert isinstance(cam, VideoSrc)
        assert ICamera.providedBy(cam)
        assert cam.topic == b''

        # Allow SUB connection handshake to complete
        time.sleep(0.1)
        pub.send(make_jpeg(color=(0, 255, 0), size=(64, 48)))

        cam.fetch_frame()
        frame = cam.get_frame()
        assert frame is not None
        assert frame.size == (64, 48)
        r, g, b = frame.getpixel((32, 24))
        assert g > 200 and r < 50 and b < 50
    finally:
        cam.cleanup()


def test_zmq_video_multipart_jpeg(zmq_pub):
    pub, address = zmq_pub
    cam = ZMQVideo(address, size=(32, 24), timeout=500)
    try:
        time.sleep(0.1)
        pub.send_multipart([b'cam0', make_jpeg(color=(0, 0, 255), size=(32, 24))])

        cam.fetch_frame()
        frame = cam.get_frame()
        assert frame is not None
        assert frame.size == (32, 24)
        r, g, b = frame.getpixel((16, 12))
        assert b > 200 and r < 50 and g < 50
    finally:
        cam.cleanup()


def test_zmq_video_timeout_returns_cleanly(zmq_pub):
    _, address = zmq_pub
    cam = ZMQVideo(address, timeout=100)
    try:
        cam.fetch_frame()
        assert cam.get_frame() is None
    finally:
        cam.cleanup()


def test_zmq_video_invalid_jpeg_preserves_frame(zmq_pub):
    pub, address = zmq_pub
    cam = ZMQVideo(address, timeout=500)
    try:
        time.sleep(0.1)
        pub.send(make_jpeg(color=(255, 0, 0), size=(40, 30)))
        cam.fetch_frame()
        first_frame = cam.get_frame()
        assert first_frame is not None

        pub.send(b'not-a-valid-jpeg')
        cam.fetch_frame()
        assert cam.get_frame() is first_frame
    finally:
        cam.cleanup()


def test_zmq_video_drains_to_latest_frame(zmq_pub):
    pub, address = zmq_pub
    cam = ZMQVideo(address, timeout=500)
    try:
        time.sleep(0.1)
        pub.send(make_jpeg(color=(255, 0, 0), size=(32, 32)))
        pub.send(make_jpeg(color=(0, 0, 255), size=(32, 32)))
        time.sleep(0.05)

        cam.fetch_frame()
        frame = cam.get_frame()
        assert frame is not None
        r, g, b = frame.getpixel((16, 16))
        assert b > 200 and r < 50
    finally:
        cam.cleanup()
