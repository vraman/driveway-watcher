import cv2

def get_camera_stream(rtsp_url=None, mock_image="plate.jpg"):
    """
    Returns an iterable of frames.
    - If rtsp_url is provided, returns frames from VideoCapture.
    - Otherwise, loops a single mock image indefinitely.
    """
    if rtsp_url:
        cap = cv2.VideoCapture(rtsp_url)
        if not cap.isOpened():
            raise RuntimeError(f"Could not open RTSP stream: {rtsp_url}")
        # Use a generator that reads frames from VideoCapture
        def generator():
            while True:
                ret, frame = cap.read()
                if not ret:
                    break
                yield frame
            cap.release()
        return generator()
    else:
        frame = cv2.imread(mock_image)
        if frame is None:
            raise FileNotFoundError(f"Mock image not found: {mock_image}")
        # Loop the mock image indefinitely
        def generator():
            while True:
                yield frame.copy()
        return generator()
