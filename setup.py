"""Minimal package metadata for local development."""

from setuptools import find_packages, setup


setup(
    name="magic-mirror-robot",
    version="0.1.0",
    description="Magic Mirror Robot Assistant MVP",
    packages=find_packages(exclude=("tests",)),
    python_requires=">=3.11",
)
