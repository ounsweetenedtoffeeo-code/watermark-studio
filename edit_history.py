"""Bounded object-edit history; page data and view state stay outside it."""
import copy
import time
from dataclasses import dataclass


@dataclass
class EditState:
    layers: list
    selected_uid: str | None


@dataclass
class EditAction:
    before: EditState
    after: EditState
    label: str


class EditHistory:
    def __init__(self, limit=100):
        self.limit = limit
        self.past = []
        self.future = []
        self.merge_key = None
        self.last_time = 0

    def clear(self):
        self.past.clear()
        self.future.clear()
        self.stop_merging()

    def stop_merging(self):
        self.merge_key = None
        self.last_time = 0

    def record(self, before, after, label, merge_key=None):
        if before.layers == after.layers:
            return
        now = time.monotonic()
        if merge_key is not None and merge_key == self.merge_key and self.past and not self.future and now-self.last_time < .7:
            self.past[-1].after = copy.deepcopy(after)
        else:
            self.past.append(EditAction(copy.deepcopy(before), copy.deepcopy(after), label))
            self.past = self.past[-self.limit:]
        self.future.clear()
        self.merge_key, self.last_time = merge_key, now

    def undo(self):
        self.stop_merging()
        if not self.past:
            return None
        action = self.past.pop()
        self.future.append(action)
        return copy.deepcopy(action.before), action.label

    def redo(self):
        self.stop_merging()
        if not self.future:
            return None
        action = self.future.pop()
        self.past.append(action)
        return copy.deepcopy(action.after), action.label

    def remap_assets(self, mapping):
        for action in self.past + self.future:
            for state in (action.before, action.after):
                for layer in state.layers:
                    layer.image_path = mapping.get(layer.image_path, layer.image_path)
