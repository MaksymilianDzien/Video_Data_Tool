import json
import math
import os
import zipfile
import xml.etree.ElementTree as ElementTree
from datetime import datetime
from PyQt5.QtWidgets import QFileDialog, QMessageBox


class Export_annotation_formats:

    #how many points does the polygon
    oval_polygon_points = 36

    def __init__(self, export_image_file_widget):

        self.export_image_file_widget = export_image_file_widget

    #function for three formats, format_name = "coco" / "yolo" / "voc"
    def export_with_dialog(self, parent_window, format_name):

        try:
            #checking frames and annotations
            export_chek_error = self.check_can_export()
            if export_chek_error:
                QMessageBox.warning(parent_window, "Export annotations", export_chek_error)
                return

            #choosing the YOLO variant
            yolo_segmentation = False
            if format_name == "yolo":
                yolo_choice = self.choose_yolo_type(parent_window)
                if yolo_choice is None:
                    return
                yolo_segmentation = yolo_choice

            #selecting the storage location and file structure
            if format_name == "coco":
                json_file_path, selected_filter = QFileDialog.getSaveFileName(
                    parent_window, "Export COCO", "annotations_coco.json", "JSON Files (*.json)")
                if not json_file_path:
                    return
                if not json_file_path.lower().endswith(".json"):
                    json_file_path += ".json"

                export_files, export_report = self.build_coco_files()
                with open(json_file_path, "w", encoding="utf-8") as json_file:
                    json_file.write(export_files["annotations_coco.json"])
                destination_text = json_file_path

            else:
                #folder or zip file
                export_destination, export_as_zip = self.choose_folder_or_zip_destination(parent_window)
                if not export_destination:
                    return

                if format_name == "yolo":
                    export_files, export_report = self.build_yolo_files(yolo_segmentation)
                else:
                    export_files, export_report = self.build_voc_files()

                if export_as_zip:
                    self.write_files_to_zip(export_files, export_destination)
                else:
                    #if the files already exist
                    existing_files = [name for name in export_files
                                      if os.path.exists(os.path.join(export_destination, name))]
                    if existing_files:
                        answer = QMessageBox.question(
                            parent_window, "Export annotations",
                            f"{len(existing_files)} file(s) already exist in this folder and will be overwritten. Continue?")
                        if answer != QMessageBox.Yes:
                            return
                    self.write_files_to_folder(export_files, export_destination)
                destination_text = export_destination

            QMessageBox.information(parent_window, "Export annotations",
                                    self.build_summary(export_report) + "\n\nSaved to:\n" + destination_text)

        #each error in a window instead of closing the program
        except Exception as export_error:
            QMessageBox.critical(parent_window, "Export annotations failed", str(export_error))

    #there any loaded frames and any annotations
    def check_can_export(self):

        image_widget = self.export_image_file_widget

        if not image_widget.All_frames:
            return "Load images or video first, then export annotations."

        if not any(image_widget.draw_rectangle.fream_annotation.values()):
            return "There are no annotations to export."

        return None

    #question regarding the YOLO type; True = segmentation, False = detection, None = cancelled
    def choose_yolo_type(self, parent_window):

        yolo_type_box = QMessageBox(parent_window)
        yolo_type_box.setWindowTitle("Export YOLO")
        yolo_type_box.setText("Select YOLO format:\n\n"
                              "Detection - every shape becomes a box (class x y w h).\n"
                              "Segmentation - every shape becomes a polygon.")
        detection_button = yolo_type_box.addButton("Detection (boxes)", QMessageBox.AcceptRole)
        segmentation_button = yolo_type_box.addButton("Segmentation (polygons)", QMessageBox.AcceptRole)
        yolo_type_box.addButton(QMessageBox.Cancel)
        yolo_type_box.exec_()

        if yolo_type_box.clickedButton() == detection_button:
            return False
        if yolo_type_box.clickedButton() == segmentation_button:
            return True
        return None

    #selection of a folder or a zip file, returns
    def choose_folder_or_zip_destination(self, parent_window):

        destination_box = QMessageBox(parent_window)
        destination_box.setWindowTitle("Export annotations")
        destination_box.setText("Save annotations to:")
        folder_button = destination_box.addButton("Folder", QMessageBox.AcceptRole)
        zip_button = destination_box.addButton("ZIP file", QMessageBox.AcceptRole)
        destination_box.addButton(QMessageBox.Cancel)
        destination_box.exec_()

        if destination_box.clickedButton() == folder_button:
            folder_path = QFileDialog.getExistingDirectory(parent_window, "Select folder for annotations")
            return folder_path, False

        if destination_box.clickedButton() == zip_button:
            zip_path, selected_filter = QFileDialog.getSaveFileName(
                parent_window, "Save ZIP file", "annotations.zip", "ZIP Files (*.zip)")
            if zip_path and not zip_path.lower().endswith(".zip"):
                zip_path += ".zip"
            return zip_path, True

        return "", False

    #one JSON file
    def build_coco_files(self):

        image_widget = self.export_image_file_widget
        label_names_by_id = self.get_label_names_by_id()
        export_report = self.new_report()

        #categories = all program labels
        coco_categories = [{"id": label["id"], "name": label["name"], "supercategory": ""}
                           for label in image_widget.label_log.current_labels]

        coco_images = []
        coco_annotations = []
        next_coco_annotation_id = 1

        #only frames that have an annotation
        for frame_index in self.get_annotated_frame_indexes():

            frame_width, frame_height = self.get_frame_size(frame_index)
            coco_images.append({"id": frame_index + 1,
                                "file_name": self.get_export_file_name(frame_index),
                                "width": frame_width, "height": frame_height})

            for annotation in image_widget.draw_rectangle.fream_annotation[frame_index]:

                #an annotation without a label is ignored
                if annotation.get("label_id") not in label_names_by_id:
                    export_report["skipped"] += 1
                    continue

                polygon_points = self.get_annotation_polygon(annotation)
                if polygon_points is None:
                    export_report["skipped"] += 1
                    continue

                box_x, box_y, box_width, box_height = self.get_bounding_box(polygon_points, frame_width, frame_height)

                #rectangle without rotation = bbox only
                if annotation["type"] == "rectangle" and not self.is_rotated(annotation):
                    segmentation = []
                    annotation_area = box_width * box_height
                else:
                    segmentation = [[round(value, 2) for point in polygon_points for value in point]]
                    annotation_area = self.get_polygon_area(polygon_points)
                    if annotation["type"] == "oval":
                        export_report["ovals_as_polygon"] += 1

                coco_annotations.append({
                    "id": next_coco_annotation_id,
                    "image_id": frame_index + 1,
                    "category_id": annotation["label_id"],
                    "bbox": [round(box_x, 2), round(box_y, 2), round(box_width, 2), round(box_height, 2)],
                    "area": round(annotation_area, 2),
                    "iscrowd": 0,
                    "segmentation": segmentation})
                next_coco_annotation_id += 1
                export_report["annotations"] += 1

            export_report["frames"] += 1

        coco_data = {
            "info": {"description": "Exported from annotation tool", "version": "1.0",
                     "date_created": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
            "licenses": [],
            "categories": coco_categories,
            "images": coco_images,
            "annotations": coco_annotations}

        export_report["labels"] = len(coco_categories)
        return {"annotations_coco.json": json.dumps(coco_data, indent=2, ensure_ascii=False)}, export_report

    #YOLO 1.1 / Ultralytics - labels/*.txt + classes.txt + data.yaml
    def build_yolo_files(self, segmentation_format):

        image_widget = self.export_image_file_widget
        export_report = self.new_report()

        #class number = position of the label in the list (starting from 0)
        class_index_by_label_id = {}
        class_names = []
        for label in image_widget.label_log.current_labels:
            class_index_by_label_id[label["id"]] = len(class_names)
            class_names.append(label["name"])

        export_files = {}
        used_file_names = set()

        for frame_index in self.get_annotated_frame_indexes():

            frame_width, frame_height = self.get_frame_size(frame_index)
            yolo_lines = []

            for annotation in image_widget.draw_rectangle.fream_annotation[frame_index]:

                if annotation.get("label_id") not in class_index_by_label_id:
                    export_report["skipped"] += 1
                    continue

                polygon_points = self.get_annotation_polygon(annotation)
                if polygon_points is None:
                    export_report["skipped"] += 1
                    continue

                class_index = class_index_by_label_id[annotation["label_id"]]

                if segmentation_format:
                    #polygon, coordinates 0-1
                    numbers = []
                    for point_x, point_y in polygon_points:
                        numbers.append(self.clamp(point_x / frame_width, 0.0, 1.0))
                        numbers.append(self.clamp(point_y / frame_height, 0.0, 1.0))
                    yolo_lines.append(f"{class_index} " + " ".join(f"{number:.6f}" for number in numbers))
                else:
                    #frame: center x, center y, width, height (0-1)
                    box_x, box_y, box_width, box_height = self.get_bounding_box(polygon_points, frame_width, frame_height)
                    center_x = (box_x + box_width / 2) / frame_width
                    center_y = (box_y + box_height / 2) / frame_height
                    yolo_lines.append(f"{class_index} {center_x:.6f} {center_y:.6f} "
                                      f"{box_width / frame_width:.6f} {box_height / frame_height:.6f}")
                    #convert an oval, a polygon, and a rotated rectangle into a frame
                    if annotation["type"] != "rectangle" or self.is_rotated(annotation):
                        export_report["shapes_as_box"] += 1

                export_report["annotations"] += 1

            if not yolo_lines:
                continue

            #txt file name = frame name without extension
            txt_name = self.make_unique_name(os.path.splitext(self.get_export_file_name(frame_index))[0], used_file_names)
            export_files[f"labels/{txt_name}.txt"] = "\n".join(yolo_lines) + "\n"
            export_report["frames"] += 1

        export_files["classes.txt"] = "\n".join(class_names) + "\n"
        export_files["data.yaml"] = self.build_yolo_yaml(class_names)

        export_report["labels"] = len(class_names)
        return export_files, export_report

    #PASCAL VOC 1.1 - Annotations/*.xml
    def build_voc_files(self):

        image_widget = self.export_image_file_widget
        label_names_by_id = self.get_label_names_by_id()
        export_report = self.new_report()

        export_files = {}
        used_file_names = set()

        for frame_index in self.get_annotated_frame_indexes():

            frame_width, frame_height = self.get_frame_size(frame_index)
            image_file_name = self.get_export_file_name(frame_index)

            #XML file root
            annotation_element = ElementTree.Element("annotation")
            ElementTree.SubElement(annotation_element, "folder").text = "images"
            ElementTree.SubElement(annotation_element, "filename").text = image_file_name
            size_element = ElementTree.SubElement(annotation_element, "size")
            ElementTree.SubElement(size_element, "width").text = str(frame_width)
            ElementTree.SubElement(size_element, "height").text = str(frame_height)
            ElementTree.SubElement(size_element, "depth").text = "3"
            ElementTree.SubElement(annotation_element, "segmented").text = "0"

            object_count = 0
            for annotation in image_widget.draw_rectangle.fream_annotation[frame_index]:

                if annotation.get("label_id") not in label_names_by_id:
                    export_report["skipped"] += 1
                    continue

                polygon_points = self.get_annotation_polygon(annotation)
                if polygon_points is None:
                    export_report["skipped"] += 1
                    continue

                box_x, box_y, box_width, box_height = self.get_bounding_box(polygon_points, frame_width, frame_height)
                x_min = int(round(box_x))
                y_min = int(round(box_y))
                x_max = max(int(round(box_x + box_width)), x_min + 1)
                y_max = max(int(round(box_y + box_height)), y_min + 1)

                object_element = ElementTree.SubElement(annotation_element, "object")
                ElementTree.SubElement(object_element, "name").text = label_names_by_id[annotation["label_id"]]
                ElementTree.SubElement(object_element, "pose").text = "Unspecified"
                ElementTree.SubElement(object_element, "truncated").text = "0"
                ElementTree.SubElement(object_element, "difficult").text = "0"
                bndbox_element = ElementTree.SubElement(object_element, "bndbox")
                ElementTree.SubElement(bndbox_element, "xmin").text = str(x_min)
                ElementTree.SubElement(bndbox_element, "ymin").text = str(y_min)
                ElementTree.SubElement(bndbox_element, "xmax").text = str(x_max)
                ElementTree.SubElement(bndbox_element, "ymax").text = str(y_max)

                object_count += 1
                export_report["annotations"] += 1
                #VOC only knows rectangles
                if annotation["type"] != "rectangle" or self.is_rotated(annotation):
                    export_report["shapes_as_box"] += 1

            if object_count == 0:
                continue

            if hasattr(ElementTree, "indent"):
                ElementTree.indent(annotation_element)

            xml_name = self.make_unique_name(os.path.splitext(image_file_name)[0], used_file_names)
            export_files[f"Annotations/{xml_name}.xml"] = (
                    '<?xml version="1.0" encoding="utf-8"?>\n'
                    + ElementTree.tostring(annotation_element, encoding="unicode") + "\n")
            export_report["frames"] += 1

        #list of labels for convenience
        export_files["labels.txt"] = "\n".join(label["name"] for label in image_widget.label_log.current_labels) + "\n"

        export_report["labels"] = len(image_widget.label_log.current_labels)
        return export_files, export_report

    #dexport report
    def new_report(self):
        return {"annotations": 0, "frames": 0, "labels": 0, "skipped": 0,
                "shapes_as_box": 0, "ovals_as_polygon": 0}

    #dictionary of label IDs -> names
    def get_label_names_by_id(self):
        return {label["id"]: label["name"] for label in self.export_image_file_widget.label_log.current_labels}

    #frame numbers that have annotations
    def get_annotated_frame_indexes(self):
        frame_annotations = self.export_image_file_widget.draw_rectangle.fream_annotation
        return sorted(frame_index for frame_index, annotations in frame_annotations.items() if annotations)

    #frame size in pixels
    def get_frame_size(self, frame_index):
        frame_pixmap = self.export_image_file_widget.All_frames[frame_index]
        return frame_pixmap.width(), frame_pixmap.height()

    #frame filename during export; for a film: movie_name_000012.png
    def get_export_file_name(self, frame_index):

        image_widget = self.export_image_file_widget
        frame_file_name = image_widget.file_frame_name[frame_index]

        if image_widget.it_is_video:
            return f"{os.path.splitext(frame_file_name)[0]}_{frame_index:06d}.png"

        return frame_file_name

    #unique name
    def make_unique_name(self, base_name, used_names):

        unique_name = base_name
        name_counter = 2
        while unique_name.lower() in used_names:
            unique_name = f"{base_name}_{name_counter}"
            name_counter += 1
        used_names.add(unique_name.lower())
        return unique_name

    #is the annotation rotated
    def is_rotated(self, annotation):
        return abs(float(annotation.get("rotation", 0.0))) > 0.001

    #shape as a list of points [(x, y), ...] in pixels
    def get_annotation_polygon(self, annotation):

        annotation_type = annotation.get("type")

        if annotation_type == "polygon":
            points = [(float(point["x"]), float(point["y"])) for point in annotation.get("points", [])]
            return points if len(points) >= 3 else None

        if annotation_type not in ("rectangle", "oval"):
            return None

        shape_x = float(annotation["x"])
        shape_y = float(annotation["y"])
        shape_width = float(annotation["width"])
        shape_height = float(annotation["height"])
        if shape_width <= 0 or shape_height <= 0:
            return None

        center_x = shape_x + shape_width / 2
        center_y = shape_y + shape_height / 2

        if annotation_type == "rectangle":
            points = [(shape_x, shape_y), (shape_x + shape_width, shape_y),
                      (shape_x + shape_width, shape_y + shape_height), (shape_x, shape_y + shape_height)]
        else:
            #oval as a polygon with many vertices
            points = []
            for point_number in range(self.oval_polygon_points):
                angle = 2 * math.pi * point_number / self.oval_polygon_points
                points.append((center_x + shape_width / 2 * math.cos(angle),
                               center_y + shape_height / 2 * math.sin(angle)))

        #rotation around the center – the same pattern as in annotation editing
        rotation_radians = math.radians(float(annotation.get("rotation", 0.0)))
        if rotation_radians:
            rotated_points = []
            for point_x, point_y in points:
                delta_x = point_x - center_x
                delta_y = point_y - center_y
                rotated_points.append(
                    (center_x + delta_x * math.cos(rotation_radians) - delta_y * math.sin(rotation_radians),
                     center_y + delta_x * math.sin(rotation_radians) + delta_y * math.cos(rotation_radians)))
            points = rotated_points

        return points

    #rectangle enclosing the points (x, y, width, height), clipped to the image
    def get_bounding_box(self, points, frame_width, frame_height):

        x_min = self.clamp(min(point[0] for point in points), 0, frame_width)
        x_max = self.clamp(max(point[0] for point in points), 0, frame_width)
        y_min = self.clamp(min(point[1] for point in points), 0, frame_height)
        y_max = self.clamp(max(point[1] for point in points), 0, frame_height)

        return x_min, y_min, x_max - x_min, y_max - y_min

    #area of a polygon
    def get_polygon_area(self, points):

        double_area = 0.0
        for point_number in range(len(points)):
            point_x, point_y = points[point_number]
            next_x, next_y = points[(point_number + 1) % len(points)]
            double_area += point_x * next_y - next_x * point_y

        return abs(double_area) / 2

    #limiting a number to a range
    def clamp(self, value, minimum_value, maximum_value):
        return max(minimum_value, min(maximum_value, value))

    #data.yaml file for Ultralytics
    def build_yolo_yaml(self, class_names):

        yaml_lines = ["path: .", "train: images", "val: images", f"nc: {len(class_names)}", "names:"]
        for class_index, class_name in enumerate(class_names):
            yaml_lines.append(f"  {class_index}: '{class_name.replace(chr(39), chr(39) * 2)}'")

        return "\n".join(yaml_lines) + "\n"

    #saving files to a folder
    def write_files_to_folder(self, export_files, destination_folder):

        for relative_path, file_text in export_files.items():
            full_path = os.path.join(destination_folder, relative_path)
            os.makedirs(os.path.dirname(full_path), exist_ok=True)
            with open(full_path, "w", encoding="utf-8", newline="\n") as export_file:
                export_file.write(file_text)

    #saving files to a ZIP archive
    def write_files_to_zip(self, export_files, zip_path):

        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zip_file:
            for relative_path, file_text in export_files.items():
                zip_file.writestr(relative_path, file_text)

    #summary text for the user
    def build_summary(self, export_report):

        summary_lines = [f"Exported {export_report['annotations']} annotations in {export_report['frames']} frames, "
                         f"{export_report['labels']} labels."]


        if export_report["shapes_as_box"]:
            summary_lines.append(f"{export_report['shapes_as_box']} shape(s) (oval, polygon or rotated) "
                                 f"were saved as boxes.")
        if export_report["ovals_as_polygon"]:
            summary_lines.append(f"{export_report['ovals_as_polygon']} oval(s) were saved as polygons.")
        if export_report["skipped"]:
            summary_lines.append(f"{export_report['skipped']} annotation(s) without label or with wrong size were skipped.")
        summary_lines.append("Only frames with annotations were exported.")

        return "\n".join(summary_lines)