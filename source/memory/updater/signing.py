"""Sign with a non-exportable Windows certificate; verify with the embedded public cert."""
import base64
import json
import os
from pathlib import Path
import subprocess

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def powershell(script, data=b'', **environment):
    shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
    environment['PSModulePath'] = str(shell.parent/'Modules') + ';' + str(Path(os.environ['ProgramFiles'])/'WindowsPowerShell/Modules')
    result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command',
                             "$ErrorActionPreference='Stop';Import-Module Microsoft.PowerShell.Security;"+script], input=data, capture_output=True,
                            env=dict(os.environ, **environment), creationflags=NO_WINDOW, timeout=30)
    if result.returncode:
        raise ValueError('배포 서명 처리 실패: '+result.stderr.decode(errors='replace')[-400:])
    return result.stdout.strip()


def create_trust(path):
    path = Path(path)
    if path.exists():
        return json.loads(path.read_text(encoding='utf-8'))
    script = r"""
$c=New-SelfSignedCertificate -Subject 'CN=MyGame Memory Publisher' -CertStoreLocation Cert:\CurrentUser\My -KeyAlgorithm RSA -KeyLength 3072 -KeyExportPolicy NonExportable -KeyUsage DigitalSignature -NotAfter (Get-Date).AddYears(15)
@{thumbprint=$c.Thumbprint;certificate=[Convert]::ToBase64String($c.RawData)}|ConvertTo-Json -Compress
"""
    trust = json.loads(powershell(script))
    path.write_text(json.dumps(trust, indent=2)+'\n', encoding='utf-8')
    return trust


def sign(data, trust):
    return powershell(r"""
$c=Get-Item ('Cert:\CurrentUser\My\'+$env:MEMORY_SIGNER)
$r=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPrivateKey($c)
$b=[Convert]::FromBase64String([Console]::In.ReadToEnd())
[Convert]::ToBase64String($r.SignData($b,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1))
""", base64.b64encode(data), MEMORY_SIGNER=trust['thumbprint'])


def verify(data, signature, trust):
    powershell(r"""
$c=New-Object Security.Cryptography.X509Certificates.X509Certificate2(,[Convert]::FromBase64String($env:MEMORY_PUBLIC_CERT))
$r=[Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($c)
$lines=[Console]::In.ReadToEnd().Split([char]10)
$s=[Convert]::FromBase64String($lines[0]);$b=[Convert]::FromBase64String($lines[1])
if (-not $r.VerifyData($b,$s,'SHA256',[Security.Cryptography.RSASignaturePadding]::Pkcs1)){throw 'Signature mismatch'}
""", signature.strip()+b'\n'+base64.b64encode(data), MEMORY_PUBLIC_CERT=trust['certificate'])
