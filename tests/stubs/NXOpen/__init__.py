"""Minimal NXOpen stub so nx_bridge/bridge.py can run OUTSIDE NX for
protocol/dispatcher smoke tests (tests/test_pipeline.py). Only what the
bridge touches at import time and on the non-CAD code paths is faked."""


class Point3d:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z


class _Enum:
    def __init__(self, name):
        self._name = name

    def __repr__(self):
        return self._name


class _PartCollection:
    Work = None

    def __iter__(self):
        return iter(())


class _UpdateManager:
    @staticmethod
    def DoUpdate(mark):
        return 0


class _FakeSession:
    Parts = _PartCollection()
    UpdateManager = _UpdateManager()
    FullReleaseNumber = "STUB.0.0"
    IsBatch = True
    _next_mark = [0]

    class MarkVisibility:
        Visible = _Enum("Visible")
        Invisible = _Enum("Invisible")

    def SetUndoMark(self, visibility, name):
        self._next_mark[0] += 1
        return self._next_mark[0]

    def UndoToMark(self, mark, name):
        pass


class Session:
    MarkVisibility = _FakeSession.MarkVisibility
    _instance = _FakeSession()

    @staticmethod
    def GetSession():
        return Session._instance


class BasePart:
    class Units:
        Millimeters = _Enum("Millimeters")
        Inches = _Enum("Inches")

    class SaveComponents:
        TrueValue = _Enum("TrueValue")
        FalseValue = _Enum("FalseValue")

    class CloseAfterSave:
        TrueValue = _Enum("TrueValue")
        FalseValue = _Enum("FalseValue")

    class CloseWholeTree:
        TrueValue = _Enum("TrueValue")
        FalseValue = _Enum("FalseValue")

    class CloseModified:
        CloseModified = _Enum("CloseModified")


class TaggedObjectManager:
    @staticmethod
    def GetTaggedObject(tag):
        raise KeyError("stub session has no objects")


class Section:
    class Mode:
        Create = _Enum("Create")
