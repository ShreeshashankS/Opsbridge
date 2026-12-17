# Mock CRM image.
# Build context is the repository root:
#   docker compose -f docker/compose.yaml build mock-crm

FROM node:20-alpine AS build

WORKDIR /app

COPY services/mock-crm/package.json ./
# No lockfile is committed yet, so install rather than ci. Once `npm install`
# has produced a package-lock.json, switch this to `npm ci` for reproducibility.
RUN npm install --no-audit --no-fund

COPY services/mock-crm/tsconfig.json ./
COPY services/mock-crm/src ./src

RUN npm run build && npm prune --omit=dev

FROM node:20-alpine AS runtime

ENV NODE_ENV=production
WORKDIR /app

COPY --from=build /app/package.json ./package.json
COPY --from=build /app/node_modules ./node_modules
COPY --from=build /app/dist ./dist

RUN addgroup -S app && adduser -S -G app app && chown -R app:app /app
USER app

EXPOSE 3001

CMD ["node", "dist/index.js"]
