# ORACLE Security Hardening Guide

**Version:** 1.0  
**Date:** 2026-05-02  
**Status:** COMPREHENSIVE SECURITY GUIDE  
**Purpose:** Complete security hardening guide for ORACLE system

---

## Table of Contents

1. [Security Overview](#security-overview)
2. [Authentication and Authorization](#authentication-and-authorization)
3. [Data Encryption](#data-encryption)
4. [Network Security](#network-security)
5. [Application Security](#application-security)
6. [System Security](#system-security)
7. [Access Control](#access-control)
8. [Security Auditing](#security-auditing)
9. [Incident Response](#incident-response)
10. [Security Checklist](#security-checklist)

---

## Security Overview

### 1.1 Security Purpose

**Purpose:** Secure ORACLE system against unauthorized access, data breaches, and security threats

**Security Goals:**

1. **Protect Data:** Ensure data confidentiality, integrity, and availability
2. **Prevent Unauthorized Access:** Control access to system resources
3. **Detect Security Events:** Monitor and respond to security incidents
4. **Comply with Regulations:** Meet security and compliance requirements
5. **Maintain Trust:** Ensure user trust in the system

### 1.2 Security Threats

**Common Security Threats:**

| Threat | Description | Impact | Mitigation |
|--------|-------------|--------|------------|
| **Unauthorized Access** | Access to system without permission | High | Authentication, authorization |
| **Data Breach** | Unauthorized access to sensitive data | Critical | Encryption, access control |
| **SQL Injection** | Malicious SQL code execution | High | Input validation, parameterized queries |
| **XSS Attacks** | Malicious script execution | Medium | Input sanitization, CSP |
| **DDoS Attacks** | Overwhelming system with requests | Medium | Rate limiting, firewall |
| **Malware** | Malicious software infection | High | Antivirus, system hardening |
| **Insider Threats** | Malicious actions by authorized users | High | Access control, monitoring |
| **Social Engineering** | Manipulating users to reveal information | Medium | Training, awareness |

---

## Authentication and Authorization

### 2.1 Authentication

**Authentication Methods:**

| Method | Description | Security Level | Use Case |
|--------|-------------|----------------|----------|
| **Password** | Username/password authentication | Medium | Local access |
| **API Key** | API key authentication | High | API access |
| **OAuth 2.0** | OAuth 2.0 authentication | High | Third-party integration |
| **JWT** | JSON Web Token authentication | High | API access |
| **Certificate** | Client certificate authentication | Very High | Service-to-service |

**Password Policy:**

| Requirement | Value | Rationale |
|-------------|-------|-----------|
| **Minimum Length** | 12 characters | Prevents brute force attacks |
| **Complexity** | Uppercase, lowercase, numbers, symbols | Increases entropy |
| **Expiration** | 90 days | Limits exposure time |
| **History** | 10 passwords | Prevents reuse |
| **Lockout** | 5 attempts | Prevents brute force attacks |

**Multi-Factor Authentication (MFA):**

- **Required:** Yes for all administrative access
- **Methods:** TOTP, SMS, hardware token
- **Backup Codes:** Yes, for recovery

### 2.2 Authorization

**Authorization Model:**

| Role | Permissions | Use Case |
|------|-------------|----------|
| **Admin** | Full system access | System administration |
| **Investigator** | Investigation access | Research users |
| **Viewer** | Read-only access | Report viewers |
| **Service** | Service-to-service access | Automated processes |

**Access Control Matrix:**

| Resource | Admin | Investigator | Viewer | Service |
|----------|-------|--------------|--------|---------|
| **System Configuration** | Read/Write | None | None | Read |
| **Investigation Data** | Read/Write | Read/Write | Read | Read |
| **User Data** | Read/Write | Read | Read | None |
| **Logs** | Read | None | None | Read |
| **Metrics** | Read | Read | Read | Read |

---

## Data Encryption

### 3.1 Encryption at Rest

**Encryption Requirements:**

| Data Type | Encryption Method | Key Management |
|-----------|------------------|----------------|
| **Database** | AES-256 | Key rotation every 90 days |
| **Files** | AES-256 | Key rotation every 90 days |
| **Backups** | AES-256 | Key rotation every 90 days |
| **Logs** | AES-256 | Key rotation every 90 days |

**Encryption Implementation:**

```bash
# Encrypt database
cryptsetup luksFormat /dev/sdb1
cryptsetup luksOpen /dev/sdb1 encrypted_db
mkfs.ext4 /dev/mapper/encrypted_db

# Encrypt files
gpg --encrypt --recipient admin@example.com file.txt

# Encrypt backups
tar -czf - /oracle/data | gpg --encrypt --recipient admin@example.com > backup.tar.gz.gpg
```

### 3.2 Encryption in Transit

**Encryption Requirements:**

| Protocol | Encryption Method | Certificate |
|----------|------------------|-------------|
| **HTTP** | TLS 1.3 | Valid certificate |
| **Database** | TLS 1.3 | Valid certificate |
| **API** | TLS 1.3 | Valid certificate |
| **SSH** | SSH-2 | Key-based authentication |

**TLS Configuration:**

```nginx
# Nginx TLS configuration
server {
    listen 443 ssl http2;
    server_name oracle.example.com;
    
    ssl_certificate /etc/ssl/certs/oracle.crt;
    ssl_certificate_key /etc/ssl/private/oracle.key;
    
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers on;
    
    ssl_session_timeout 1d;
    ssl_session_cache shared:SSL:10m;
    ssl_session_tickets off;
}
```

### 3.3 Key Management

**Key Management Best Practices:**

| Practice | Description |
|----------|-------------|
| **Key Generation** | Use cryptographically secure random number generator |
| **Key Storage** | Store keys in hardware security module (HSM) or key management service (KMS) |
| **Key Rotation** | Rotate keys every 90 days |
| **Key Revocation** | Revoke compromised keys immediately |
| **Key Backup** | Backup keys securely (encrypted) |
| **Key Access** | Limit key access to authorized personnel only |

---

## Network Security

### 4.1 Firewall Configuration

**Firewall Rules:**

| Port | Protocol | Source | Destination | Action |
|------|----------|--------|-------------|--------|
| **22** | SSH | Trusted IPs | Server | Allow |
| **443** | HTTPS | Any | Server | Allow |
| **7474** | HTTP | Localhost | Server | Allow |
| **7687** | Bolt | Localhost | Server | Allow |
| **6333** | HTTP | Localhost | Server | Allow |
| **3000** | HTTP | Localhost | Server | Allow |
| **9090** | HTTP | Localhost | Server | Allow |
| **9093** | HTTP | Localhost | Server | Allow |
| **All** | All | Any | Server | Deny |

**Firewall Implementation:**

```bash
# UFW firewall configuration
ufw default deny incoming
ufw default allow outgoing
ufw allow from 192.168.1.0/24 to any port 22
ufw allow from any to any port 443
ufw allow from 127.0.0.1 to any port 7474
ufw allow from 127.0.0.1 to any port 7687
ufw allow from 127.0.0.1 to any port 6333
ufw allow from 127.0.0.1 to any port 3000
ufw allow from 127.0.0.1 to any port 9090
ufw allow from 127.0.0.1 to any port 9093
ufw enable
```

### 4.2 Network Segmentation

**Network Segmentation:**

| Network | Purpose | Access |
|---------|---------|--------|
| **DMZ** | Public-facing services | Limited access |
| **Internal** | Internal services | Internal access only |
| **Database** | Database services | Database access only |
| **Management** | Management services | Admin access only |

**VLAN Configuration:**

```bash
# VLAN configuration
vlan 10
  name DMZ
  description Public-facing services
  untagged 1-10
  tagged 20-30

vlan 20
  name Internal
  description Internal services
  untagged 11-20
  tagged 30

vlan 30
  name Database
  description Database services
  untagged 21-30
  tagged 20

vlan 40
  name Management
  description Management services
  untagged 31-40
  tagged 20
```

### 4.3 DDoS Protection

**DDoS Protection Measures:**

| Measure | Description | Implementation |
|---------|-------------|----------------|
| **Rate Limiting** | Limit request rate per IP | Nginx rate limiting |
| **Connection Limiting** | Limit concurrent connections | Nginx connection limiting |
| **IP Blacklisting** | Block malicious IPs | Firewall rules |
| **CDN** | Use CDN for DDoS protection | Cloudflare, AWS CloudFront |
| **Load Balancing** | Distribute traffic across servers | HAProxy, Nginx |

**Rate Limiting Configuration:**

```nginx
# Nginx rate limiting
limit_req_zone $binary_remote_addr zone=api_limit:10m rate=10r/s;
limit_conn_zone $binary_remote_addr zone=conn_limit:10m;

server {
    limit_req zone=api_limit burst=20 nodelay;
    limit_conn conn_limit 10;
}
```

---

## Application Security

### 5.1 Input Validation

**Input Validation Rules:**

| Input Type | Validation | Sanitization |
|------------|-------------|--------------|
| **String** | Length, characters, encoding | Escape special characters |
| **Number** | Range, type | Convert to appropriate type |
| **Date** | Format, range | Parse and validate |
| **Email** | Format, domain | Validate and normalize |
| **URL** | Format, protocol | Validate and normalize |
| **File** | Type, size, content | Scan for malware |

**Input Validation Implementation:**

```python
# Input validation example
from pydantic import BaseModel, validator
import re

class EntityInput(BaseModel):
    name: str
    type: str
    confidence: float
    
    @validator('name')
    def validate_name(cls, v):
        if not re.match(r'^[a-zA-Z0-9\s\-\.]+$', v):
            raise ValueError('Invalid name format')
        if len(v) > 255:
            raise ValueError('Name too long')
        return v
    
    @validator('type')
    def validate_type(cls, v):
        valid_types = ['PERSON', 'ORGANIZATION', 'LOCATION', 'EVENT']
        if v not in valid_types:
            raise ValueError(f'Invalid type: {v}')
        return v
    
    @validator('confidence')
    def validate_confidence(cls, v):
        if not 0 <= v <= 1:
            raise ValueError('Confidence must be between 0 and 1')
        return v
```

### 5.2 SQL Injection Prevention

**SQL Injection Prevention:**

| Technique | Description | Example |
|-----------|-------------|---------|
| **Parameterized Queries** | Use parameterized queries | `WHERE name = $name` |
| **ORM** | Use ORM frameworks | SQLAlchemy |
| **Input Validation** | Validate input before use | Pydantic validation |
| **Least Privilege** | Use least privilege database user | Read-only user for queries |

**Parameterized Query Example:**

```python
# Good: Parameterized query
cursor.execute(
    "SELECT * FROM entities WHERE name = %s",
    (entity_name,)
)

# Bad: String concatenation
cursor.execute(
    f"SELECT * FROM entities WHERE name = '{entity_name}'"
)
```

### 5.3 XSS Prevention

**XSS Prevention:**

| Technique | Description | Example |
|-----------|-------------|---------|
| **Input Sanitization** | Sanitize input before storage | `bleach.clean()` |
| **Output Encoding** | Encode output before rendering | `html.escape()` |
| **CSP** | Use Content Security Policy | `Content-Security-Policy` header |
| **HTTPOnly Cookies** | Use HTTPOnly cookies | `HttpOnly` flag |

**XSS Prevention Implementation:**

```python
# Input sanitization
import bleach

def sanitize_input(text):
    return bleach.clean(text, tags=[], attributes={}, styles=[], strip=True)

# Output encoding
import html

def encode_output(text):
    return html.escape(text)

# CSP header
Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'
```

---

## System Security

### 6.1 System Hardening

**System Hardening Checklist:**

| Item | Status | Notes |
|------|--------|-------|
| **Disable unused services** | Required | Disable all unused services |
| **Remove unused packages** | Required | Remove all unused packages |
| **Update system** | Required | Keep system updated |
| **Configure firewall** | Required | Configure firewall rules |
| **Disable root login** | Required | Disable SSH root login |
| **Use key-based authentication** | Required | Use SSH keys |
| **Configure SELinux** | Optional | Enable SELinux |
| **Configure AppArmor** | Optional | Enable AppArmor |

**System Hardening Commands:**

```bash
# Disable unused services
systemctl disable bluetooth
systemctl disable cups

# Remove unused packages
apt autoremove

# Update system
apt update && apt upgrade -y

# Configure firewall
ufw enable

# Disable root login
sed -i 's/PermitRootLogin yes/PermitRootLogin no/' /etc/ssh/sshd_config

# Use key-based authentication
sed -i 's/PasswordAuthentication yes/PasswordAuthentication no/' /etc/ssh/sshd_config
```

### 6.2 File Permissions

**File Permissions:**

| File/Directory | Permissions | Owner | Group |
|----------------|-------------|-------|-------|
| **/oracle/** | 750 | oracle | oracle |
| **/oracle/data/** | 700 | oracle | oracle |
| **/oracle/logs/** | 750 | oracle | oracle |
| **/oracle/config/** | 600 | oracle | oracle |
| **/oracle/.env** | 600 | oracle | oracle |

**File Permission Commands:**

```bash
# Set file permissions
chmod 750 /oracle/
chmod 700 /oracle/data/
chmod 750 /oracle/logs/
chmod 600 /oracle/config/*
chmod 600 /oracle/.env

# Set ownership
chown -R oracle:oracle /oracle/
```

### 6.3 Log Security

**Log Security:**

| Measure | Description | Implementation |
|---------|-------------|----------------|
| **Log Rotation** | Rotate logs regularly | logrotate |
| **Log Encryption** | Encrypt sensitive logs | GPG encryption |
| **Log Access Control** | Limit log access | File permissions |
| **Log Backup** | Backup logs regularly | Automated backup |
| **Log Retention** | Retain logs for required period | 30 days for application logs, 1 year for audit logs |

**Log Rotation Configuration:**

```bash
# /etc/logrotate.d/oracle
/oracle/logs/*.log {
    daily
    rotate 30
    compress
    delaycompress
    missingok
    notifempty
    create 0640 oracle oracle
    sharedscripts
    postrotate
        systemctl reload oracle
    endscript
}
```

---

## Access Control

### 7.1 User Management

**User Management:**

| Action | Command | Notes |
|--------|---------|-------|
| **Create user** | `useradd -m -s /bin/bash oracle` | Create oracle user |
| **Delete user** | `userdel -r oracle` | Delete oracle user |
| **Modify user** | `usermod -aG docker oracle` | Add user to group |
| **List users** | `getent passwd` | List all users |
| **Lock user** | `usermod -L oracle` | Lock user account |
| **Unlock user** | `usermod -U oracle` | Unlock user account |

**User Management Commands:**

```bash
# Create oracle user
useradd -m -s /bin/bash oracle
usermod -aG docker oracle

# Set password
passwd oracle

# Lock user
usermod -L oracle

# Unlock user
usermod -U oracle
```

### 7.2 sudo Configuration

**sudo Configuration:**

| User | Permissions | Purpose |
|------|-------------|---------|
| **oracle** | ALL=(ALL) NOPASSWD: /usr/bin/systemctl * oracle* | Manage oracle service |
| **admin** | ALL=(ALL) ALL | Full system access |
| **viewer** | ALL=(ALL) NOPASSWD: /usr/bin/journalctl -u oracle* | View oracle logs |

**sudo Configuration File:**

```bash
# /etc/sudoers.d/oracle
oracle ALL=(ALL) NOPASSWD: /usr/bin/systemctl * oracle*
admin ALL=(ALL) ALL
viewer ALL=(ALL) NOPASSWD: /usr/bin/journalctl -u oracle*
```

---

## Security Auditing

### 8.1 Audit Logging

**Audit Events:**

| Event | Level | Details |
|-------|-------|---------|
| **User Login** | Info | Username, IP, timestamp |
| **User Logout** | Info | Username, timestamp |
| **Failed Login** | Warning | Username, IP, timestamp |
| **Privilege Escalation** | Warning | Username, command, timestamp |
| **Configuration Change** | Warning | User, change, timestamp |
| **Data Access** | Info | User, resource, timestamp |
| **Data Modification** | Warning | User, resource, change, timestamp |
| **Security Event** | Critical | Event type, details, timestamp |

**Audit Log Format:**

```json
{
  "timestamp": "2026-05-02T14:30:00.000Z",
  "level": "INFO",
  "event": "user_login",
  "user": "oracle",
  "ip": "192.168.1.100",
  "details": {
    "method": "ssh",
    "success": true
  }
}
```

### 8.2 Security Monitoring

**Security Monitoring:**

| Metric | Target | Alert Threshold |
|--------|--------|-----------------|
| **Failed Login Rate** | <1% | >5% |
| **Privilege Escalation Rate** | <0.1% | >1% |
| **Configuration Change Rate** | <1/hour | >10/hour |
| **Data Access Rate** | <1000/hour | >10000/hour |
| **Security Event Rate** | 0 | >0 |

**Security Monitoring Commands:**

```bash
# Monitor failed logins
grep "Failed password" /var/log/auth.log | tail -100

# Monitor privilege escalation
grep "sudo:" /var/log/auth.log | tail -100

# Monitor configuration changes
grep "configuration" /var/log/oracle/audit.log | tail -100
```

---

## Incident Response

### 9.1 Incident Response Plan

**Incident Response Phases:**

| Phase | Description | Duration |
|-------|-------------|----------|
| **Detection** | Identify security incident | <1 hour |
| **Containment** | Limit incident impact | <4 hours |
| **Eradication** | Remove threat | <24 hours |
| **Recovery** | Restore systems | <48 hours |
| **Lessons Learned** | Document and improve | <1 week |

**Incident Response Team:**

| Role | Responsibilities | Contact |
|------|------------------|---------|
| **Incident Commander** | Coordinate response | admin@example.com |
| **Security Analyst** | Analyze incident | security@example.com |
| **System Administrator** | Restore systems | sysadmin@example.com |
| **Communications** | Communicate with stakeholders | comms@example.com |

### 9.2 Incident Response Procedures

**Detection:**

1. Monitor security alerts
2. Analyze logs and metrics
3. Identify suspicious activity
4. Determine incident severity

**Containment:**

1. Isolate affected systems
2. Disable compromised accounts
3. Block malicious IPs
4. Preserve evidence

**Eradication:**

1. Remove malware
2. Patch vulnerabilities
3. Reset compromised credentials
4. Update security controls

**Recovery:**

1. Restore from backups
2. Verify system integrity
3. Monitor for recurrence
4. Document lessons learned

---

## Security Checklist

### 10.1 Pre-Deployment Checklist

- [ ] Configure authentication (passwords, MFA)
- [ ] Configure authorization (roles, permissions)
- [ ] Enable encryption at rest (database, files, backups)
- [ ] Enable encryption in transit (TLS, SSH)
- [ ] Configure firewall rules
- [ ] Configure network segmentation
- [ ] Implement input validation
- [ ] Implement SQL injection prevention
- [ ] Implement XSS prevention
- [ ] Harden system (disable unused services, update system)
- [ ] Configure file permissions
- [ ] Configure log rotation
- [ ] Configure audit logging
- [ ] Configure security monitoring
- [ ] Test incident response procedures

### 10.2 Post-Deployment Checklist

- [ ] Monitor authentication events
- [ ] Monitor authorization events
- [ ] Monitor encryption status
- [ ] Monitor network traffic
- [ ] Monitor application security
- [ ] Monitor system security
- [ ] Review audit logs
- [ ] Review security metrics
- [ ] Update security controls as needed
- [ ] Conduct security audits

---

**Document Status:** ✅ COMPLETE  
**Last Updated:** 2026-05-02  
**Next Review:** After Phase 0 implementation
