<?php
// Fetch a user-supplied URL for display, without letting the server be used to
// reach internal or local resources (SSRF, CWE-918).
//
// Policy, applied to the first request and to every redirect hop:
//   - only http:// and https:// (no file://, php://, gopher://, ...);
//   - every address the host resolves to (IPv4 and IPv6) must be public: no
//     loopback, private, link-local, CGNAT, multicast, reserved or unspecified
//     ranges, including IPv4-mapped / NAT64-embedded IPv4;
//   - the connection is pinned to the address that was checked (CURLOPT_CONNECT_TO),
//     so a second DNS answer cannot redirect it (DNS rebinding);
//   - redirects are followed by hand, at most MAX_REDIRECTS, each hop re-checked.

const MAX_REDIRECTS = 5;
const MAX_BYTES = 1048576;

function cidr_contains(string $cidr, string $ip): bool {
    list($net, $bits) = explode('/', $cidr);
    $ipb = @inet_pton($ip);
    $netb = @inet_pton($net);
    if ($ipb === false || $netb === false || strlen($ipb) !== strlen($netb)) {
        return false;
    }
    $bits = (int)$bits;
    $bytes = intdiv($bits, 8);
    if (substr($ipb, 0, $bytes) !== substr($netb, 0, $bytes)) {
        return false;
    }
    $rem = $bits % 8;
    if ($rem === 0) {
        return true;
    }
    $mask = (0xFF << (8 - $rem)) & 0xFF;
    return (ord($ipb[$bytes]) & $mask) === (ord($netb[$bytes]) & $mask);
}

function is_public_ip(string $ip): bool {
    if (filter_var($ip, FILTER_VALIDATE_IP) === false) {
        return false;
    }
    $bin = inet_pton($ip);
    if (strlen($bin) === 16) {
        // IPv4-mapped (::ffff:a.b.c.d) and NAT64 (64:ff9b::a.b.c.d): judge the IPv4 part.
        if (cidr_contains('::ffff:0:0/96', $ip) || cidr_contains('64:ff9b::/96', $ip)) {
            return is_public_ip(inet_ntop(substr($bin, 12)));
        }
        $blocked = ['::/128', '::1/128', 'fc00::/7', 'fe80::/10', 'fec0::/10', 'ff00::/8',
                    '100::/64', '2001:db8::/32', '2002::/16'];
    } else {
        $blocked = ['0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8',
                    '169.254.0.0/16', '172.16.0.0/12', '192.0.0.0/24', '192.168.0.0/16',
                    '198.18.0.0/15', '224.0.0.0/4', '240.0.0.0/4'];
    }
    foreach ($blocked as $cidr) {
        if (cidr_contains($cidr, $ip)) {
            return false;
        }
    }
    return true;
}

// Returns [scheme, host, port, ip] for an allowed URL, or null.
function check_url(string $url) {
    $parts = parse_url($url);
    if ($parts === false || !isset($parts['scheme'], $parts['host'])) {
        return null;
    }
    $scheme = strtolower($parts['scheme']);
    if ($scheme !== 'http' && $scheme !== 'https') {
        return null;
    }
    $host = trim($parts['host'], '[]');
    $port = isset($parts['port']) ? (int)$parts['port'] : ($scheme === 'https' ? 443 : 80);
    if (filter_var($host, FILTER_VALIDATE_IP) !== false) {
        $ips = [$host];
    } else {
        $ips = gethostbynamel($host) ?: [];
        $aaaa = @dns_get_record($host, DNS_AAAA) ?: [];
        foreach ($aaaa as $rec) {
            if (isset($rec['ipv6'])) {
                $ips[] = $rec['ipv6'];
            }
        }
    }
    if (count($ips) === 0) {
        return null;
    }
    foreach ($ips as $ip) {
        if (!is_public_ip($ip)) {
            return null;
        }
    }
    return [$scheme, $host, $port, $ips[0]];
}

function fetch_url(string $url) {
    for ($hop = 0; $hop <= MAX_REDIRECTS; $hop++) {
        $target = check_url($url);
        if ($target === null) {
            return null;
        }
        list(, , $port, $ip) = $target;
        $pinned = (strpos($ip, ':') !== false) ? '[' . $ip . ']' : $ip;
        $ch = curl_init($url);
        // Accumulate the body through a write callback so the cap holds even on
        // chunked responses, where CURLOPT_MAXFILESIZE (Content-Length based) is
        // not honoured. Returning fewer bytes than received aborts the transfer.
        $body = '';
        $too_big = false;
        curl_setopt_array($ch, [
            CURLOPT_FOLLOWLOCATION => false,
            CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
            CURLOPT_REDIR_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS,
            CURLOPT_CONNECT_TO => ['::' . $pinned . ':' . $port],
            CURLOPT_CONNECTTIMEOUT => 5,
            CURLOPT_TIMEOUT => 10,
            CURLOPT_MAXFILESIZE => MAX_BYTES,
            CURLOPT_WRITEFUNCTION => function ($ch, $chunk) use (&$body, &$too_big) {
                $len = strlen($chunk);
                if (strlen($body) + $len > MAX_BYTES) {
                    $too_big = true;
                    return 0; // signal an error to curl, aborting the transfer
                }
                $body .= $chunk;
                return $len;
            },
        ]);
        $ok = curl_exec($ch);
        $status = curl_getinfo($ch, CURLINFO_RESPONSE_CODE);
        $next = curl_getinfo($ch, CURLINFO_REDIRECT_URL);
        curl_close($ch);
        if ($ok === false && !$too_big) {
            return false;
        }
        if ($status >= 300 && $status < 400 && $next) {
            $url = $next;
            continue;
        }
        return $body;
    }
    return null;
}

if (isset($_GET['url']) && is_string($_GET['url'])) {
    $url = $_GET['url'];

    $response = fetch_url($url);

    echo "<h1>Fetched Content</h1>";
    if ($response === null) {
        echo "<p>This URL is not allowed: only public http(s) addresses can be fetched.</p>";
    } elseif ($response === false) {
        echo "<p>The URL could not be fetched.</p>";
    } else {
        echo "<pre>" . htmlspecialchars($response) . "</pre>";
    }
} else {
    echo "No URL provided.";
}
?>
