import assert from 'node:assert/strict'
import test from 'node:test'
import { prod_client_input, show_prod_client_section, uses_builtin_proxy } from '../src/lib/prod_client_settings.ts'

test('uses_builtin_proxy checks the trimmed certificate path', () => {
  assert.equal(uses_builtin_proxy({ public_url: '', root_ca_file: '  cert.pem  ' }), true)
  assert.equal(uses_builtin_proxy({ public_url: '', root_ca_file: '  ' }), false)
})

test('prod_client_input trims values and clears the certificate for an external proxy', () => {
  assert.deepEqual(prod_client_input('  https://prod.example  ', false, '  cert.pem  '), {
    public_url: 'https://prod.example', root_ca_file: '',
  })
  assert.deepEqual(prod_client_input('  https://prod.example  ', true, '  cert.pem  '), {
    public_url: 'https://prod.example', root_ca_file: 'cert.pem',
  })
})

test('show_prod_client_section is enabled only for Dev', () => {
  assert.equal(show_prod_client_section('dev'), true)
  assert.equal(show_prod_client_section('prod'), false)
  assert.equal(show_prod_client_section(null), false)
  assert.equal(show_prod_client_section(undefined), false)
})
