FROM node:24-bookworm-slim AS build

WORKDIR /app/typescript_agent
COPY typescript_agent/package*.json ./
RUN npm ci
COPY typescript_agent/ ./
RUN npm run build

FROM node:24-bookworm-slim AS runtime

WORKDIR /app
ENV NODE_ENV=production \
    HOST=0.0.0.0 \
    PORT=3000 \
    AGENT_RESEARCHER_ROOT=/app \
    AGENT_RESEARCHER_PYTHON=/opt/venv/bin/python \
    AGENT_KNOWLEDGE_DB=/app/.agent-knowledge/demo.sqlite3

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv \
 && rm -rf /var/lib/apt/lists/*
COPY requirements.txt ./
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt
COPY agent_researcher ./agent_researcher
RUN mkdir -p /app/.agent-knowledge

COPY typescript_agent/package*.json ./typescript_agent/
RUN npm ci --omit=dev --prefix ./typescript_agent
COPY --from=build /app/typescript_agent/dist ./typescript_agent/dist

EXPOSE 3000
CMD ["node", "/app/typescript_agent/dist/src/main.js"]
