"""Setup script for GovDeals Auction Hunter."""

from setuptools import setup, find_packages

with open("requirements.txt") as f:
    requirements = [line.strip() for line in f if line.strip() and not line.startswith("#")]

setup(
    name="govdeals",
    version="0.1.0",
    description="CLI tool for hunting deals on GovDeals.com auctions",
    author="Steve",
    packages=find_packages(),
    install_requires=requirements,
    entry_points={
        "console_scripts": [
            "govdeals=govdeals.cli:main",
        ],
    },
    python_requires=">=3.8",
    classifiers=[
        "Development Status :: 3 - Alpha",
        "Intended Audience :: End Users/Desktop",
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Programming Language :: Python :: 3.8",
        "Programming Language :: Python :: 3.9",
        "Programming Language :: Python :: 3.10",
        "Programming Language :: Python :: 3.11",
    ],
)
