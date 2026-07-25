from . import _Enum


class Feature:
    class BooleanType:
        Create = _Enum("Create")
        Unite = _Enum("Unite")
        Subtract = _Enum("Subtract")
        Intersect = _Enum("Intersect")
