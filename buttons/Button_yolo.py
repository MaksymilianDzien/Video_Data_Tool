# Approach modeled on https://github.com/V171/yolo-labeling-tool (MIT license):
import os
import cv2
import numpy as np
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QImage
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QProgressDialog,
    QPushButton, QVBoxLayout)


class Yolo_options_dialog(QDialog):

    def __init__(self, parent, model_path, confidence, iou_threshold, all_frames, skip_duplicates):
        super().__init__(parent)
        self.setWindowTitle("YOLO auto annotation")
        self.setMinimumWidth(460)

        # model path + browse button
        self.model_path_input = QLineEdit(model_path)
        browse_button = QPushButton("Browse...")
        browse_button.clicked.connect(self.browse_model)

        model_row_layout = QHBoxLayout()
        model_row_layout.addWidget(self.model_path_input, 1)
        model_row_layout.addWidget(browse_button)

        # minimal confidence of detection
        self.confidence_input = QDoubleSpinBox()
        self.confidence_input.setRange(0.01, 1.0)
        self.confidence_input.setSingleStep(0.05)
        self.confidence_input.setValue(confidence)

        # IoU: used by NMS in the model and to skip duplicates of existing annotations
        self.iou_input = QDoubleSpinBox()
        self.iou_input.setRange(0.05, 1.0)
        self.iou_input.setSingleStep(0.05)
        self.iou_input.setValue(iou_threshold)

        # current frame or all frames
        self.scope_input = QComboBox()
        self.scope_input.addItems(["Current frame", "All frames"])
        self.scope_input.setCurrentIndex(1 if all_frames else 0)

        # skip detection if the same label already exists in this place
        self.skip_duplicates_input = QCheckBox("Skip detections overlapping existing annotations (same label)")
        self.skip_duplicates_input.setChecked(skip_duplicates)

        form_layout = QFormLayout()
        form_layout.addRow("Model (.pt):", model_row_layout)
        form_layout.addRow("Confidence:", self.confidence_input)
        form_layout.addRow("IoU threshold:", self.iou_input)
        form_layout.addRow("Run on:", self.scope_input)
        form_layout.addRow(self.skip_duplicates_input)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Run")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        main_layout = QVBoxLayout(self)
        main_layout.addLayout(form_layout)
        main_layout.addWidget(buttons)

    # choose file with weights
    def browse_model(self):
        model_path, selected_filter = QFileDialog.getOpenFileName(
            self, "Select YOLO model", self.model_path_input.text(), "YOLO model (*.pt);;All files (*)")

        if model_path:
            self.model_path_input.setText(model_path)

    # do not close dialog if model file does not exist
    def accept(self):
        if not os.path.isfile(self.model_path_input.text().strip()):
            QMessageBox.warning(self, "YOLO auto annotation", "Select an existing model file.")
            return

        super().accept()

    def get_values(self):
        return (
            self.model_path_input.text().strip(),
            self.confidence_input.value(),
            self.iou_input.value(),
            self.scope_input.currentIndex() == 1,
            self.skip_duplicates_input.isChecked(),
        )


class Button_yolo:

    default_confidence = 0.25
    default_iou_threshold = 0.5

    # polygon simplification
    polygon_simplify = 0.002

    def __init__(self, main_window, yolo_button):

        # main window
        self.main_window = main_window

        # connect button to auto annotation
        self.yolo_button = yolo_button
        self.yolo_button.setToolTip("YOLO auto annotation")
        self.yolo_button.clicked.connect(self.open_yolo_dialog)

        # model is loaded once and reused until the path changes
        self.model = None
        self.model_path = ""

        # last used settings
        self.confidence = self.default_confidence
        self.iou_threshold = self.default_iou_threshold
        self.run_on_all_frames = False
        self.skip_duplicates = True

    # show options and start annotation
    def open_yolo_dialog(self):

        if not self.main_window.image.All_frames:
            QMessageBox.information(self.main_window, "YOLO auto annotation", "Load an image or video first.")
            return

        dialog = Yolo_options_dialog(
            self.main_window, self.model_path, self.confidence, self.iou_threshold,
            self.run_on_all_frames, self.skip_duplicates)

        if dialog.exec_() != QDialog.Accepted:
            return

        (model_path, self.confidence, self.iou_threshold,
         self.run_on_all_frames, self.skip_duplicates) = dialog.get_values()

        if not self.load_model(model_path):
            return

        self.run_auto_annotation()

    # load model
    def load_model(self, model_path):

        if self.model is not None and model_path == self.model_path:
            return True

        # ultralytics is imported here, so the app starts even without this package
        try:
            from ultralytics import YOLO
        except ImportError:
            QMessageBox.critical(
                self.main_window, "YOLO auto annotation",
                "Package 'ultralytics' is not installed.\n\nInstall it with:\npip install ultralytics")
            return False

        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.model = YOLO(model_path)
            self.model_path = model_path
            return True
        except Exception as error:
            self.model = None
            self.model_path = ""
            QMessageBox.critical(self.main_window, "Load model failed", str(error))
            return False
        finally:
            QApplication.restoreOverrideCursor()

    # run model on current frame or on all frames
    def run_auto_annotation(self):

        image = self.main_window.image
        draw_rectangle = image.draw_rectangle

        if self.run_on_all_frames:
            frame_indexes = list(range(len(image.All_frames)))
        else:
            frame_indexes = [image.index_frame]

        progress = QProgressDialog("Running YOLO...", "Cancel", 0, len(frame_indexes), self.main_window)
        progress.setWindowTitle("YOLO auto annotation")
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(500)

        added_total = 0
        skipped_total = 0
        was_canceled = False
        has_failed = False

        try:
            for step, frame_index in enumerate(frame_indexes):

                # setValue also refreshes the window, so cancel button works
                progress.setValue(step)
                if progress.wasCanceled():
                    was_canceled = True
                    break

                frame_bgr = self.pixmap_to_bgr(image.All_frames[frame_index])
                detections = self.detect_objects(frame_bgr)

                added_count, skipped_count = self.add_detections_to_frame(frame_index, detections)
                added_total += added_count
                skipped_total += skipped_count

        except Exception as error:
            has_failed = True
            QMessageBox.critical(self.main_window, "YOLO auto annotation failed", str(error))
        finally:
            progress.setValue(len(frame_indexes))

        # refresh right panel + image, one undo step for the whole run
        if added_total:
            draw_rectangle.current_annotations_changed()
            image.update()

            commit_to_undo = draw_rectangle.on_annotion_comit
            if callable(commit_to_undo):
                commit_to_undo()

        if has_failed:
            return

        summary = f"Added annotations: {added_total}\nSkipped duplicates: {skipped_total}"
        if was_canceled:
            summary += "\n\nCanceled - annotations from already processed frames were kept."
        QMessageBox.information(self.main_window, "YOLO auto annotation", summary)

    # QPixmap (RGB) -> numpy BGR, which ultralytics expects from cv2-like arrays
    @staticmethod
    def pixmap_to_bgr(pixmap):

        q_image = pixmap.toImage().convertToFormat(QImage.Format_RGB888)
        width = q_image.width()
        height = q_image.height()
        bytes_per_line = q_image.bytesPerLine()

        buffer = q_image.constBits()
        buffer.setsize(height * bytes_per_line)

        # every row can have padding at the end, cut it
        rows = np.frombuffer(buffer, dtype=np.uint8).reshape(height, bytes_per_line)
        rgb_frame = np.ascontiguousarray(rows[:, :width * 3].reshape(height, width, 3))

        return cv2.cvtColor(rgb_frame, cv2.COLOR_RGB2BGR)

    # predict one frame, result is a list of dicts in image pixel coordinates
    def detect_objects(self, frame_bgr):

        results = self.model.predict(
            frame_bgr, conf=self.confidence, iou=self.iou_threshold, verbose=False)

        detections = []
        for result in results:
            names = result.names

            # order: obb -> masks -> boxes
            if result.obb is not None and len(result.obb) > 0:
                detections += self.read_obb(result, names)
            elif result.masks is not None and len(result.masks) > 0:
                detections += self.read_masks(result, names)
            elif result.boxes is not None and len(result.boxes) > 0:
                detections += self.read_boxes(result, names)

        return detections

    # oriented boxes -> rectangle with rotation
    def read_obb(self, result, names):

        detections = []
        rotated_boxes = result.obb.xywhr.cpu().numpy()
        class_ids = result.obb.cls.cpu().numpy().astype(int)

        for (center_x, center_y, width, height, angle), class_id in zip(rotated_boxes, class_ids):
            detections.append({
                "type": "rectangle",
                "label": names[class_id],
                "x": float(center_x - width / 2),
                "y": float(center_y - height / 2),
                "width": float(width),
                "height": float(height),
                "rotation": float(np.degrees(angle)) % 360,
            })

        return detections

    # segmentation masks -> polygons
    def read_masks(self, result, names):

        detections = []
        class_ids = result.boxes.cls.cpu().numpy().astype(int)

        for polygon_points, class_id in zip(result.masks.xy, class_ids):

            if len(polygon_points) < 3:
                continue

            polygon_points = self.simplify_polygon(polygon_points)
            if len(polygon_points) < 3:
                continue

            detections.append({
                "type": "polygon",
                "label": names[class_id],
                "points": [{"x": float(x), "y": float(y)} for x, y in polygon_points],
                "rotation": 0.0,
            })

        return detections

    # normal boxes -> rectangle
    def read_boxes(self, result, names):

        detections = []
        boxes_xyxy = result.boxes.xyxy.cpu().numpy()
        class_ids = result.boxes.cls.cpu().numpy().astype(int)

        for (x_min, y_min, x_max, y_max), class_id in zip(boxes_xyxy, class_ids):
            detections.append({
                "type": "rectangle",
                "label": names[class_id],
                "x": float(x_min),
                "y": float(y_min),
                "width": float(x_max - x_min),
                "height": float(y_max - y_min),
                "rotation": 0.0,
            })

        return detections

    # remove not needed points of mask contour
    def simplify_polygon(self, polygon_points):

        contour = np.asarray(polygon_points, dtype=np.float32).reshape(-1, 1, 2)
        epsilon = self.polygon_simplify * cv2.arcLength(contour, True)
        simplified_contour = cv2.approxPolyDP(contour, epsilon, True)

        return simplified_contour.reshape(-1, 2)

    # add detections of one frame to the annotations, return
    def add_detections_to_frame(self, frame_index, detections):

        image = self.main_window.image
        draw_rectangle = image.draw_rectangle
        label_log = image.label_log

        existing_annotations = draw_rectangle.fream_annotation.get(frame_index, [])
        new_annotations = []
        skipped_count = 0

        for detection in detections:

            # label_id only if label already exists (not create label for skipped detection)
            label_id = self.find_label_id(detection["label"])

            if self.skip_duplicates and label_id is not None:
                if self.is_duplicate(detection, label_id, existing_annotations + new_annotations):
                    skipped_count += 1
                    continue

            # create new label
            if label_id is None:
                label_id = label_log.add_label_to_list(detection["label"])

            annotation = \
                {
                    "id": draw_rectangle.next_annotation_id,
                    "type": detection["type"],
                    "label_id": label_id,
                    "rotation": detection["rotation"],
                    "layer": 1,
                    "visible": True,
                    "locked": False,
                    "pinned": False,
                }

            if detection["type"] == "polygon":
                annotation["points"] = detection["points"]
            else:
                annotation["x"] = detection["x"]
                annotation["y"] = detection["y"]
                annotation["width"] = detection["width"]
                annotation["height"] = detection["height"]

            draw_rectangle.next_annotation_id += 1
            new_annotations.append(annotation)

        if new_annotations:
            # like with hand-drawn annotation: old ones go 1 layer back, new ones are in front
            draw_rectangle.all_other_annotations__back(frame_index)
            draw_rectangle.fream_annotation.setdefault(frame_index, []).extend(new_annotations)

        return len(new_annotations), skipped_count

    # id of existing label or None
    def find_label_id(self, label_name):

        for label in self.main_window.image.label_log.current_labels:
            if label["name"] == label_name:
                return label["id"]

        return None

    # same label and IoU >= threshold with any annotation
    def is_duplicate(self, detection, label_id, annotations):

        detection_bounds = self.get_bounds(detection)

        for annotation in annotations:
            if annotation.get("label_id") != label_id:
                continue

            if self.calculate_iou(detection_bounds, self.get_bounds(annotation)) >= self.iou_threshold:
                return True

        return False

    # bounding box (x_min, y_min, x_max, y_max) of rectangle / oval / polygon with rotation
    @staticmethod
    def get_bounds(shape):

        if shape.get("type") == "polygon":
            corners = np.array([[point["x"], point["y"]] for point in shape["points"]], dtype=float)
        else:
            x, y = shape["x"], shape["y"]
            width, height = shape["width"], shape["height"]
            corners = np.array([[x, y], [x + width, y], [x + width, y + height], [x, y + height]], dtype=float)

        # shapes are rotated around the center of their bounding rectangle
        rotation = shape.get("rotation", 0) or 0
        if rotation:
            center = (corners.min(axis=0) + corners.max(axis=0)) / 2
            angle = np.radians(rotation)
            rotation_matrix = np.array([[np.cos(angle), -np.sin(angle)],
                                        [np.sin(angle), np.cos(angle)]])
            corners = (corners - center) @ rotation_matrix.T + center

        return (corners[:, 0].min(), corners[:, 1].min(), corners[:, 0].max(), corners[:, 1].max())

    # IoU of two boxes (x_min, y_min, x_max, y_max)
    @staticmethod
    def calculate_iou(box_a, box_b):

        inter_width = min(box_a[2], box_b[2]) - max(box_a[0], box_b[0])
        inter_height = min(box_a[3], box_b[3]) - max(box_a[1], box_b[1])

        if inter_width <= 0 or inter_height <= 0:
            return 0.0

        intersection = inter_width * inter_height
        area_a = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
        area_b = (box_b[2] - box_b[0]) * (box_b[3] - box_b[1])
        union = area_a + area_b - intersection

        return intersection / union if union > 0 else 0.0