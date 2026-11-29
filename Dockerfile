FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend ./frontend
COPY scripts/build.mjs ./scripts/build.mjs
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home tik
COPY app ./app
COPY fixtures ./fixtures
COPY --from=frontend /build/dist ./dist
RUN mkdir /data && chown tik:tik /data
USER tik
ENV TIK_ENV=test TIK_DATA_DIR=/data
EXPOSE 8000
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8000","--no-access-log"]
