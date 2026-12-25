# TopFit website

The Next.js app behind https://topfit.duckdns.org. The [main README](../README.md) covers the whole project.

```bash
npm ci
API_PROXY_TARGET=http://localhost:8000 npm run dev
```

Then open http://localhost:3000. The API must be running on port 8000: see "Native path" in the main README.

| Folder                   | What is in it                                                                         |
| ------------------------ | ------------------------------------------------------------------------------------- |
| `src/app`                | Pages and the colour and type tokens (`globals.css`)                                  |
| `src/components/landing` | The home page sections                                                                |
| `src/components/vendor`  | Components adapted from other libraries, credited in [THIRD_PARTY.md](THIRD_PARTY.md) |
| `src/lib`                | API client, filters and formatting                                                    |
| `e2e`                    | Playwright and axe tests with a mocked API                                            |

Checks: `npm run lint`, `npx tsc --noEmit`, `npx vitest run`, `npm run build` and `npm run test:a11y`.
