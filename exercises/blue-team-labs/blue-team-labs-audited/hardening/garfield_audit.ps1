# READ-ONLY sample. Run explicitly on your authorized lab/domain with AD tools.
# Supply real identities; this script does not alter ACLs or replication policy.
param(
  [Parameter(Mandatory=$true)][string]$TargetUser,
  [Parameter(Mandatory=$true)][string]$RodcName,
  [Parameter(Mandatory=$true)][string]$ScriptDirectory
)
Import-Module ActiveDirectory
$user = Get-ADUser -Identity $TargetUser -Properties scriptPath,adminCount
$user | Select-Object DistinguishedName,scriptPath,adminCount
(Get-Acl ("AD:\" + $user.DistinguishedName)).Access |
  Select-Object IdentityReference,ActiveDirectoryRights,ObjectType,InheritedObjectType,InheritanceType,IsInherited,AccessControlType
Get-Acl -LiteralPath $ScriptDirectory | Format-List Owner,AccessToString
Get-ADDomainControllerPasswordReplicationPolicy -Identity $RodcName -Allowed
Get-ADDomainControllerPasswordReplicationPolicy -Identity $RodcName -Denied
# Inspect parent ACLs, nested groups, inheritance and effective permissions too.
# managedBy is metadata: do not assume it automatically grants administrative rights.
