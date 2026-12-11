# syntax=docker/dockerfile:1
FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    python3 \
    python3-pip \
    python3-dev \
    && rm -rf /var/lib/apt/lists/*

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 \
    libglib2.0-0 \
    libsm6 \
    libxext6 \
    libxrender1 \
    libasound2 libasound2-plugins alsa-utils \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /final_project

COPY requirements.txt .
RUN pip3 install --default-timeout=300 --retries=10 --ignore-installed setuptools -r requirements.txt

COPY . .

ENTRYPOINT ["/bin/bash"]
