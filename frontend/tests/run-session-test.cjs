const { mkdtempSync, rmSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join } = require('node:path');
const { spawnSync } = require('node:child_process');
const { buildSync } = require('esbuild');

const directory = mkdtempSync(join(tmpdir(), 'magpie-session-test-'));
try {
  for (const name of ['local-time', 'time-picker', 'usage-time-filter', 'session-lifecycle', 'key-issuance', 'key-refresh', 'catalog-loading', 'model-provider-selection', 'provider-discovery', 'provider-discovery-race', 'provider-group-edit', 'provider-name-edit', 'provider-drawer-save', 'model-test', 'edit-selection', 'model-prices', 'admin-password', 'history-retention', 'a2ui-surface', 'a2ui-admin']) {
    const output = join(directory, `${name}.cjs`);
    buildSync({ entryPoints: [`tests/${name}.test.ts`], outfile: output,
      bundle: true, platform: 'node', format: 'cjs', logLevel: 'warning',
      alias: {'@clr/angular': './tests/clarity-test-stub.ts'} });
    const result = spawnSync(process.execPath, [output], { stdio: 'inherit' });
    if (result.error) throw result.error;
    if (result.status !== 0) { process.exitCode = result.status ?? 1; break; }
  }
} finally {
  rmSync(directory, { recursive: true, force: true });
}
