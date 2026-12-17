# Web image.
# Build context is the repository root:
#   docker compose -f docker/compose.yaml build web
#
# This is a development image: it runs Vite with hot reload against a bind
# mounted src directory. A production image would run `npm run build` and serve
# the static output from nginx or S3/CloudFront — see docs/deployment.md.

FROM node:20-alpine

WORKDIR /app

COPY apps/web/package.json ./
RUN npm install --no-audit --no-fund

COPY apps/web/tsconfig.json ./
COPY apps/web/vite.config.ts ./
COPY apps/web/tailwind.config.js ./
COPY apps/web/postcss.config.js ./
COPY apps/web/index.html ./
COPY apps/web/src ./src

EXPOSE 5173

CMD ["npm", "run", "dev"]
