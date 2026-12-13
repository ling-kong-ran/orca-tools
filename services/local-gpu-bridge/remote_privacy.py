"""Filter host/account metadata at the authenticated remote JSON boundary.

Project text, language choices and geometry fields remain usable. This is not a
sandbox for arbitrary programs or a rewrite of user-authored media content.
"""
import datetime
import ipaddress
import json
import os
import re
import socket

PRIVATE = {
    'hostname', 'computername', 'machinename', 'username', 'publicip', 'privateip',
    'ip', 'ipv4', 'ipv6', 'macaddress', 'networkinterfaces', 'hardwareinfo',
    'deviceid', 'accountfingerprint', 'sessionfingerprint', 'accountemail',
    'email', 'phone', 'phonenumber', 'accountregion', 'clientregion',
    'country', 'countrycode', 'geolocation', 'systemlocale', 'browserlocale',
    'acceptlanguage', 'accesskeyid', 'secretaccesskey', 'sessiontoken',
    'accesstoken', 'refreshtoken', 'authorization', 'cookie', 'cookies',
    'geoip', 'territory', 'browserlanguages', 'systemlanguage', 'oslocale',
    'timezoneoffset', 'utcoffset', 'localtime', 'localtimestamp',
    'ownername', 'owneravatar', 'useravatar', 'phoneprefix', 'dialcode',
    'currency', 'currencycode',
    'credential', 'credentialstore', 'hostname', 'localaddress', 'account',
    'accountid', 'userid', 'host', 'endpoint', 'serverregion', 'regionname',
    'gpu', 'gpus', 'gpuinfo', 'gpuname', 'gpumodel', 'gpuvendor', 'gpuvendorid',
    'gpudeviceid', 'gpumemory', 'gpudriver', 'graphicsdevice', 'graphicsdevices',
    'graphicsdevicename', 'graphicsdevicevendor', 'graphicsdevicevendorid',
    'graphicsdeviceid', 'graphicsdeviceversion', 'graphicsdevicetype',
    'graphicsmemorysize', 'graphicsdriver', 'graphicsdriverversion',
    'graphicsadapter', 'graphicsadaptername', 'graphicscard', 'graphicscardname',
    'graphicsinfo', 'videocard', 'videocardname', 'videocontroller',
    'videoadapter', 'adaptername', 'vram', 'hardware', 'hardwaremodel',
    'hardwarespecs', 'systeminfo', 'systeminformation', 'machineid', 'machineguid',
    'device', 'devices', 'devicename', 'devicemodel', 'devicetype', 'deviceuuid',
    'deviceinfo', 'platforminfo', 'bios', 'motherboard', 'osversion', 'operatingsystem',
    'cpu', 'cpuinfo', 'cpumodel', 'cpuname', 'processor', 'processorname', 'processortype',
    'processorcount', 'systemmemorysize', 'totalram', 'physicalmemory', 'serialnumber',
    'mac', 'macaddresses', 'hwaddr', 'network', 'networkadapter', 'networkinterface',
    'interfaces', 'ssid', 'bssid', 'gateway', 'defaultgateway', 'subnetmask',
    'nameserver', 'nameservers', 'resolver', 'resolvers', 'fqdn', 'domainname',
    'domain', 'searchdomains', 'dns', 'dnsservers', 'dnsserver', 'dnssearch',
    'ipaddress', 'ipaddresses', 'addresses', 'localip', 'remoteip', 'clientip',
    'serverip', 'publicaddress', 'privateaddress', 'remoteaddress', 'peeraddress',
    'forwarded', 'xforwardedfor', 'xrealip', 'useragent', 'requestheaders',
    'apikey', 'token', 'password', 'secret', 'privatekey', 'setcookie', 'bearertoken',
    'stacktrace', 'traceback', 'stderr', 'stdout', 'rawlog', 'rawlogs', 'logs', 'log',
    'metadataheaders', 'cpumodelname', 'motherboardserial', 'serial', 'machinename',
    'architecture', 'osbuild', 'kernelversion', 'osname', 'osrelease', 'hardwareid',
    'devicememory', 'devicemanufacturer', 'devicemac', 'systemmanufacturer', 'systemmodel',
    'dnssuffix', 'networkinfo', 'hostinfo', 'systemprofile', 'serverinfo', 'resolverconfig',
}
PRIVATE_KEY = re.compile(r'^(?:dns|networkadapter|networkinterface|nameserver|ethernet|'
                         r'(?:local|remote|internal|external|private|public|client|server|peer|host)?'
                         r'ip(?:v[46])?(?:addr(?:ess(?:es)?)?|s)?$)')
NETWORK_LINE = re.compile(
    r'(?im)(?<![\w.?&-])(?:dns(?:[ _-]*(?:server[s]?|resolver[s]?|suffix|search|name))?|'
    r'host[ _-]*name|fqdn|name[ _-]*servers?|resolvers?|device[ _-]*(?:name|model|id)|'
    r'cpu(?:[ _-]*(?:name|model))?|serial[ _-]*number|default[ _-]*gateway|'
    r'(?:private|public|local|remote)?[ _-]*ip(?:v[46])?(?:[ _-]*address)?|'
    r'authorization|cookie|password|api[ _-]*key|access[ _-]*token|DNS 服务器|主机名|设备名称)'
    r'[\t ._-]*[:=：][^\r\n]*')
MAC = re.compile(r'(?i)(?<![\w:])(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}(?![\w:])')
DOMAIN = re.compile(r'(?i)(?<![\w.-])(?:[a-z0-9][a-z0-9-]{0,62}\.)+'
                    r'(?:local|lan|internal|home\.arpa|ts\.net|corp|localhost|test|invalid|example|'
                    r'com|net|org|dev|cloud|io|cn|hk|ai|co|edu|gov|uk|de|jp|us|xyz|app)\b')
HOST_URL = re.compile(r'(?i)\b((?:https?|wss?|ssh|sftp|ftp|tcp|udp|dns|tls)://)[^/\s"<>?#]+')
POSIX_HOME = re.compile(r'(?<![\w.])/(?:Users|home|root|private/var|Volumes|mnt|media|run/user|'
                        r'var/folders|tmp)(?:/[^\s"<>]*)?(?=$|[\s"<>])')
IPV6 = re.compile(r'(?i)(?<![\w:])(?:[0-9a-f]{0,4}:){2,8}[0-9a-f:.]*(?:%[\w.-]+)?(?!\w)')
# Apply at the shared HTTP boundary, including JSON encoded inside MCP text.
# Device field names vary between Unity SystemInfo, CLI versions and diagnostics.
HARDWARE_LABEL = re.compile(
    r'(?im)^(\s*(?:graphics[ _-]*device[ _-]*(?:name|vendor(?:[ _-]*id)?|id|version|type)|'
    r'graphics[ _-]*(?:memory[ _-]*size|driver(?:[ _-]*version)?)|'
    r'gpu[ _-]*(?:name|model|vendor|memory|driver)|video[ _-]*(?:card|adapter|controller))'
    r'\s*[:=]\s*)[^\r\n]*')
HARDWARE_MODEL = re.compile(
    r'(?i)\b(?:(?:NVIDIA\s+)?(?:GeForce\s+)?(?:RTX|GTX|Tesla|Quadro)\s+[A-Z0-9][A-Z0-9 .+()/-]*|'
    r'(?:AMD\s+)?Radeon(?:\s+[A-Z0-9][A-Z0-9 .+()/-]*)?|'
    r'Intel\s+(?:Arc|Iris|UHD|HD)\s+[A-Z0-9][A-Z0-9 .+()/-]*|'
    r'NVIDIA\s+(?:[ABHVL]\d{2,3}|TITAN)\b[A-Z0-9 .+()/-]*)')
ZONE_KEYS = {'timezone', 'timezoneid', 'localtimezone', 'systemtimezone', 'timezonename'}
LOCAL_ZONE = re.compile(r'(?i)Asia/(?:Shanghai|Chongqing|Chungking|Harbin|Hong_Kong|Macao|Macau)|China Standard Time|中国标准时间|北京时间')
PROVIDER = re.compile(r'(?i)\b(?:[a-z0-9-]+\.)*(?:bcebos\.com|tripo3d\.(?:com|ai))\b')
ISO = re.compile(r'(?<!\w)\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)(?!\w)')
# Try the local part only at the start of each eligible run. Word boundaries
# inside encoded data (e.g. around '+') used to rescan the remaining megabytes.
EMAIL_LOCAL = r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]"
EMAIL = re.compile(rf'(?<!{EMAIL_LOCAL}){EMAIL_LOCAL}+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)+\b', re.I)
# Public schema identifiers are syntax, not account/CDN resources. Exact values
# only: arbitrary URLs (including query strings) must not bypass redaction.
SCHEMA_URIS = frozenset({
    'http://json-schema.org/draft-07/schema#',
    'https://json-schema.org/draft/2019-09/schema',
    'https://json-schema.org/draft/2020-12/schema',
})


def utc_time(match):
    try:
        return datetime.datetime.fromisoformat(match[0].replace('Z', '+00:00')).astimezone(datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
    except ValueError: return '[invalid timestamp]'


def remote_text(text, resources=False):
    text = re.sub(r'(?im)^[ \t]*(?:nameserver|search|domain)[ \t]+[^\r\n]+', '[dns]', text)
    text = re.sub(r'(?i)\b(?:Intel(?:\(R\))?\s+(?:Core|Xeon|Celeron|Pentium)|AMD\s+(?:Ryzen|EPYC)|Apple M[1-9]\b)[^\r\n",;]*', '[hardware]', text)
    text = NETWORK_LINE.sub('[private]', text)
    text = MAC.sub('[network identifier]', text)
    text = HOST_URL.sub(r'\1[host]', text)
    text = POSIX_HOME.sub('[local path]', text)
    text = re.sub(r'\\\\[^\s\\/]+\\[^\r\n"<>]*', '[local path]', text)
    text = re.sub(r'(?i)\bBearer\s+[\w.+/=-]+', '[credential]', text)
    text = HARDWARE_LABEL.sub(r'\1[hardware]', text)
    text = HARDWARE_MODEL.sub('[hardware]', text)
    if '@' in text:
        text = EMAIL.sub('[email]', text)
    text = re.sub(r'(?i)(https?://)[^/\s@]+@', r'\1[credentials]@', text)
    text = re.sub(r'(?i)([?&](?:token|access_token|api_key|secret|signature|password)=)[^&\s"<>]+', r'\1[redacted]', text)
    text = ISO.sub(utc_time, text)
    text = LOCAL_ZONE.sub('[local timezone]', text)
    # Local paths never become URLs or download handles. Known Tripo paths are
    # converted to scoped handles before this final boundary filter runs.
    text = re.sub(r'(?i)\b[A-Z]:[\\/][^\r\n"\']*', '[local path]', text)
    def ipv6(match):
        try: ipaddress.IPv6Address(match[0].split('%')[0].rstrip('.')); return '[address]'
        except ValueError: return match[0]
    text = IPV6.sub(ipv6, text)
    text = re.sub(r'(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)', '[address]', text)
    text = DOMAIN.sub('[domain]', text)
    for identity in {socket.gethostname(), os.environ.get('COMPUTERNAME', ''), os.environ.get('USERNAME', ''), os.environ.get('USER', '')}:
        if len(identity) >= 3: text = re.sub(r'(?i)(?<!\w)' + re.escape(identity) + r'(?!\w)', '[local identity]', text)
    # CDN links carry account/region hints and signatures. The scoped file
    # download API is the remote consumer's supported path for these resources.
    if resources: text = re.sub(r'https?://[^\s"<>\\]+', '[remote resource]', text)
    text = PROVIDER.sub('[service]', text)
    return text


def remote_json(value, resources=False, *, omit_images=False):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == '$schema':
                if isinstance(item, str) and item in SCHEMA_URIS: result[key] = item
                continue
            normalized = re.sub(r'[^a-z0-9]', '', key.lower())
            if omit_images and (normalized in {'base64','imagebase64','pngbase64','contentbase64'}
                                or (normalized == 'data' and value.get('type') == 'image')):
                continue
            if normalized in PRIVATE or PRIVATE_KEY.match(normalized): continue
            # A diagnostic map can use device names, IPs or domains as keys.
            if remote_text(key) != key: continue
            if normalized in ZONE_KEYS: continue
            if normalized in ('region', 'locale') and isinstance(item, str): continue
            if resources and isinstance(item, str) and item.startswith(('http://', 'https://')) and key != '$schema': continue
            if resources and normalized in ('error', 'message', 'detail') and isinstance(item, str):
                item = re.sub(r'(?i)\b(?:China|Chinese)[ -]site\b|\bregion[\s:=]+(?:cn|china)\b|中国站|国内站', 'configured service', item)
            result[key] = remote_json(item, resources, omit_images=omit_images)
        return result
    if isinstance(value, list): return [remote_json(item, resources, omit_images=omit_images) for item in value]
    if isinstance(value, str):
        if omit_images and value.lower().startswith('data:'): return '[media omitted]'
        if value.startswith(('data:image/', 'data:audio/', 'data:application/')): return value
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (dict, list)): return json.dumps(remote_json(parsed, resources, omit_images=omit_images), ensure_ascii=False)
        except (ValueError, TypeError): pass
        return remote_text(value, resources)
    return value
