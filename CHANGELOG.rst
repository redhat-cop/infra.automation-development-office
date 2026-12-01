==================================
Infra Ado Collection Release Notes
==================================

.. contents:: Topics

v2.2.0
======

Major Changes
-------------

- bootstrap_controller - The generated ``configs/controller/*.yml`` are frozen the same way (references in the file, values in ``aap_vault.yml`` under ``vault_topology_cfg_*``), and the OpenShift Virt job template ships blank gateway, DNS, static IP and IP range survey defaults. The generated provision playbook falls back to the encrypted environment defaults when the survey answer is blank. Re-run Bootstrap with Override all to update an existing repository.
- bootstrap_generate_env_vars - Internal hostnames, domains, API URLs, application endpoints, SMTP relays, IP addresses and LDAP base DNs in the generated ``group_vars/all/<env>/`` files are now stored in the encrypted vault files by default. The plaintext ``vars_*.yml`` keep every variable name and hold a ``vault_topology_*`` reference, so roles and generated playbooks work unchanged on Controller and standalone. Set ``generate_env_vars_encrypt_topology`` to ``false`` (or Preflight ``vault.encrypt_topology``) to keep them readable.

Minor Changes
-------------

- bootstrap_controller - Added the job template ``ADO | Create VM — Self Service``. It runs the same provision playbook and ``ocp_virtualization`` role as ``ADO | Provision OpenShift Virt VM`` (the Advanced template, unchanged), with a short survey: project, VM name, approved image, approved size (Small, Medium, Large) and start. Launch-time variables are off. The template is generated only when the OpenShift Virt self-service policy is enabled with at least one image, size and project.
- bootstrap_controller - The raw Git push steps (vars-only, pre-apply and post-configs) now run the credential gate after staging and on the commit.
- bootstrap_generate_env_vars - Added ``ado_topology.py`` with ``audit``, ``audit-configs``, ``status``, ``thaw``, ``freeze``, ``freeze-configs`` and ``migrate`` commands. It never prints a topology value and never rewrites Git history.
- bootstrap_generate_env_vars - ``component_config.openshift_virt.self_service`` is normalized into ``openshift_virt_self_service_policy`` in ``vars_openshift_virt.yml`` (approved images, sizes, projects and the defaults for storage, network, root disk and login). It is written only when preflight supplies it.
- bootstrap_generate_playbook_repo - Added a credential gate (``ado_credential_gate.py``) that blocks credential file names, private keys, token patterns and literal secrets. It runs after ``git add -A`` and before the commit, and against ``HEAD`` before ``git push``. The generated repository also gets ``.githooks/pre-push`` and the gate.
- bootstrap_generate_playbook_repo - The ``.gitignore`` block now always lists ``.vault_pass``, ``.vault-pass``, ``tmp-ado-preflight-*.json`` and the existing plaintext preflight patterns, in every git mode.
- bootstrap_generate_playbook_repo - The credential gate reports ``plaintext-topology`` for internal hostnames, endpoints, addresses and address ranges left in plaintext ``group_vars`` or ``configs`` (``repo`` profile). An environment named ``test`` or ``molecule`` is no longer exempt; only a test directory above ``group_vars``/``configs`` is. The detection rules are shipped as ``.githooks/ado_topology_rules.py``.
- bootstrap_generate_playbook_repo - ``ado-provision-openshift-virt-vm-bootstrap.yml`` serves both templates. In Self Service mode the role values come from the policy and a pre-task refuses any value outside it, including values passed as extra variables. A read-only ResourceQuota check refuses a size the project quota clearly cannot hold. Advanced mode resolves values exactly as before.
- playbooks/aws - Keep nested ``playbooks/aws/<service>/`` layout; document that ansible-core >= 2.17 resolves dotted FQCNs such as ``infra.automation_development_office.aws.ec2.ado_ec2_instance_*``. Hub import noise for those FQCNs and for Contoller seed playbooks under ``roles/bootstrap_generate_playbook_repo/files/playbooks/`` is mitigated by shipping ``.ansible-lint`` exclude paths (see also packaging change for Hub lint). Add CI that builds the collection artifact and runs ``ansible-playbook --syntax-check`` on the seven nested AWS FQCNs plus the Contoller AWS seed wrappers that import them.
- plugins - Added the filter ``ocp_virt_self_service_guard``.
- plugins - Added the filters ``ocp_virt_self_service_violations`` and ``ocp_virt_quota_shortfalls``.
- tests - Added ``test_no_hardcoded_credentials.py`` (retired fallback passwords, secret-named keys with literal values, credentials in URLs, token and key patterns, vault password files and plaintext exports) and ``test_role_credential_resolution.py`` (Quay, dirsrv, Developer Hub). Every exception in the guard is listed with its reason.

Security Fixes
--------------

- bootstrap_generate_playbook_repo - The Self Service guard in ``ado-provision-openshift-virt-vm-bootstrap.yml`` no longer trusts variables a caller can replace. It checks the final values the roles read (including ``name_space``, ``ocp_namespace_name`` and ``state``), reads the policy from ``vars_openshift_virt.yml`` instead of ``openshift_virt_self_service_policy``, and parses the final cloud-init instead of comparing it with an expected variable. It runs when the template mode is ``self_service`` or the AAP job template name says Self Service, and an unknown ``ado_vm_template_mode`` is refused. An ``ado_vm_template_mode=advanced`` extra variable on a template AAP does not name Self Service is still not guarded; AAP must not accept launch variables for that template (see the ``ocp_virtualization`` README).

Bugfixes
--------

- CI - Add ``scripts/check_ansible_doc_hub_import.py`` and an ``Ansible-doc Hub Import Check`` job that builds the collection and runs ``ansible-doc`` without ``amazon.aws`` installed.
- CI - Removed ``#!/usr/bin/env python3`` shebangs from ``scripts/check_ansible_doc_hub_import.py``, ``scripts/check_docs_plugin_refs.py``, and ``scripts/check_nested_aws_playbook_fqcns.py`` so partner certification ansible-test sanity ``shebang`` passes. Wired certification workflow ``AH_TOKEN`` to the existing ``AUTOMATION_HUB_TOKEN`` repository secret. The ``all_green`` job now asserts ``sanity`` and ``build-import`` results as well, so a failed matrix cannot leave the aggregate green.
- bootstrap_controller - The OpenShift Virt job-template defaults are read through Ansible instead of a raw YAML read, so Vault references resolve.
- bootstrap_generate_env_vars - The RHBK ``ldap_config`` vault template no longer ships a bind credential; the Preflight federation bind password fills it. The gateway-auth and onboard-Keycloak steps no longer overwrite an encrypted ``aap_vault.yml``.
- bootstrap_generate_playbook_repo - Fixed Bootstrap failing at ``Commit generated files`` with ``CREDENTIAL GATE ... configs/controller_projects.yml plaintext-topology scm_url`` on runs that do not use AAP. The rendered project config carried the Git URL in plaintext, and the pass that routes Controller config topology into Vault only ran for AAP-enabled runs, after the commit. The role now runs the same ``topology_freeze_configs.yml`` pass right after it renders the file, so the committed file holds only a Vault reference.
- bootstrap_generate_playbook_repo - The OpenShift Virt provision seed computes its effective gateway and DNS servers under their own variable names, because a blank survey answer is an extra variable that ``set_fact`` cannot replace.
- bootstrap_generate_playbook_repo - The VPN access seed playbook no longer ships a default user password (it uses ``vault_lab_user_password`` or the request and stops with a message when neither exists), and the LDAP modify seed no longer ships a Directory Manager bind password (it uses ``vault_ldap_bind_password``) and no longer logs the bind arguments.
- bootstrap_generate_playbook_repo - The credential gate no longer treats ``changeme``, ``change-me``, ``password123`` or ``passw0rd`` as synthetic markers, and it recognises camelCase credential keys such as ``userPassword`` and ``bindCredential``.
- bootstrap_generate_playbook_repo - ``ado-provision-openshift-virt-vm-bootstrap.yml`` rendered an empty ``cloud_init_network_data`` as a newline (or ``None``, depending on the Ansible version) when no static IP was set. The DHCP case is now an explicit empty string; the static text is unchanged.
- bootstrap_generate_playbook_repo - ``local_components.py`` takes the Vault password file from ``ANSIBLE_VAULT_PASSWORD_FILE`` instead of a ``.vault_pass`` inside the repository.
- collection packaging - Ship ``.ansible-lint`` in the collection tarball (removed from ``build_ignore``) so Automation Hub / partner certification can apply the production profile and exclude paths. Exclude role-level ``roles/*/tests`` scaffolding and local editor/hook dirs (``.cursor``, ``.claude``, ``.githooks``) from the build; CI continues to use collection ``tests/`` and ``extensions/molecule``.
- ec2_ami_copy - Inline AWS auth/region documentation instead of ``extends_documentation_fragment: amazon.aws.*`` so ``ansible-doc`` succeeds during Hub import when those fragments are not installed. Documented options/aliases/env fallbacks align with amazon.aws 8.x ``aws_argument_spec``.
- install_aap - License activation after an install now targets the route of the platform that run installed. It used the configured AAP hostname first, which can be a different, already-existing AAP, so ``Wait for Controller config API before license activation`` retried against the wrong host for five minutes and failed. License-only runs still use the configured hostname.
- install_aap - ``Wait for Controller config API before license activation`` reported only ``attempts: 30, censored`` because of ``no_log``. The failure now names the host, the last HTTP status and whether the installed platform or the configured hostname was used. The admin password is never printed.
- install_aap - ``infra.aap_utilities.aap_ocp_install`` detects the AAP 2.7 gateway with one ``GET <route>/api/`` and no retry. When the gateway had not identified itself yet, the role waited for controller/hub/EDA routes that 2.7 does not create and failed an install that had succeeded, and a requested license (``rhn``/``manifest``) made that failure fatal. The rescue now re-checks the gateway ``/api/`` with retries (``install_aap_gateway_recheck_retries`` and ``install_aap_gateway_recheck_delay``), accepts the install when it answers as an AAP gateway, and continues to the license step. If the gateway never answers, it fails with the route and a pointer to the platform status.
- install_dirsrv - The smoke-test user no longer gets a fixed password. It uses ``dirsrv.test_user_password`` or a password generated for the run, and the rendered LDIF is removed from the pod and the controller.
- molecule - Removed the committed ``.vault_pass`` and ``.vault-pass`` files and the unused encrypted ``group_vars/all/vault.yml`` from the ``integration_rhel_services_management`` and ``ocp_htpasswd_admin`` scenarios. ``ocp_htpasswd_admin`` takes ``ANSIBLE_VAULT_PASSWORD_FILE`` from the environment.
- molecule - Scenario fixtures and docs no longer carry realistic passwords (``redhat123``, ``knuckle``, ``changeme``, ``StrongAdminPassword123!``, ``QuayFormPass1``). Fixture values are marked ``SYNTHETIC`` and the htpasswd scenario reads ``MOLECULE_HTPASSWD_PASS`` from the environment.
- ocp_dev_hub / bootstrap_generate_env_vars - ``dev_hub_backend_secret`` no longer defaults to ``changeme-backend-secret``. The role reuses the value in ``rhdh-secrets`` or generates one.
- ocp_quay - The PostgreSQL password and ``DATABASE_SECRET_KEY`` are no longer shipped as ``quaypass`` / ``changeme-secret-key``. They are supplied (``ocp_quay_db_password`` / ``ocp_quay_database_secret_key``), read from the ``quay-db-credentials`` Secret, adopted from an earlier install's ``quay-config-secret``, or generated once. The StatefulSet reads the password through ``secretKeyRef``. An existing database whose password cannot be found stops the run with a clear message instead of being re-keyed.
- plugins/filter - Add ansible-doc sidecar YAML for ``tls_first_pem_trust_bundle``, ``tls_pem_looks_like_certificate``, ``tls_split_pem_certificates``, and ``tls_trust_bundle_from_secret`` so Automation Hub import can render filter documentation. Piped inputs use ``_input``; ``tls_first_pem_trust_bundle`` documents variadic positional candidates; ``tls_trust_bundle_from_secret`` clarifies leaf-only vs self-signed CA handling.

Documentation Changes
---------------------

- docs - Remove collection-template RST scaffolding for plugins/roles that are not in the collection, and regenerate ``docs/collections/`` with antsibull-docs so indexes match real plugins. Add ``scripts/check_docs_plugin_refs.py`` (CI) so the built artifact cannot reintroduce docs that reference missing plugins or roles.
- ocp_virtualization - Removed a duplicated "Two job templates, one playbook and role" section and documented how Self Service is enforced and where that stops.

New Modules
-----------

- infra.automation_development_office.rhel_stig_cac_report - Build structured STIG findings from OpenSCAP results.
- infra.automation_development_office.rhel_stig_cac_resolve - Resolve STIG controls to SCAP rules and write an OpenSCAP tailoring file.

v2.1.4
======

Major Changes
-------------

- rhel_stig_cac - Results are mapped to STIG IDs, vulnerability IDs, SV rule IDs and SRG IDs, written as ``stig-<N>-<phase>-findings.json`` with the OpenSCAP results XML and HTML report, and published as the AAP job artifact ``ado_stig_cac``.
- rhel_stig_cac - Reworked into an audit-first workflow with modes ``audit`` (default), ``prepare``, ``remediate`` and ``verify``. Audit changes nothing on the host except evidence files. Remediation needs ``rhel_stig_cac_remediation_approved``, ``rhel_stig_cac_recovery_confirmed`` and an explicit ``rhel_stig_cac_controls`` list, refuses protected controls (FIPS, SSH, SSSD/IdM, authentication, sudo, firewall) unless allowed, and fails when a selected control is still not compliant.

Minor Changes
-------------

- ansible-lint CI stays offline and now requires the production profile. ``args[module]`` and ``jinja[invalid]`` are no longer skipped. ``no-log-password`` is reported as a warning.
- bootstrap_controller - Add GitLab onboard workflow with native AAP approval, status comments, and issue close-on-success; shared GitLab connection settings move to group_vars/all (vault for token) and out of JT surveys.
- bootstrap_controller - The ``ADO | RHEL STIG Hardening`` survey asks for mode, controls, approval, recovery confirmation and allowed protected controls instead of ``rhel_stig_cac_remediate``. The RHEL workflow node therefore audits by default.
- bootstrap_generate_env_vars - Honor ``component_config.rhbk.clients[].create_client`` (default yes) so ADO provisions only the Keycloak clients it should manage. Existing clients keep their application OIDC configuration and are omitted from generated ``rhbk_clients``.
- bootstrap_generate_env_vars - Install AAP Minimal Footprint applies a thin supported ``aap_ocp_install`` profile (Controller/EDA replicas=1, ``create_preload_data=false``, ``projects_persistence=false`` unless a projects PVC is explicitly enabled) without disabling Hub/EDA or inventing CPU/memory request cuts.
- bootstrap_generate_env_vars - Install AAP OpenShift component selection (``install_controller`` / ``install_hub`` / ``install_eda``) is independent of ``minimal_footprint``. Hub file StorageClass inherits General ``storage`` unless ``hub_storage_override`` is set. Controller projects persistence and EDA replicas are passed through when configured.
- bootstrap_generate_env_vars - Map Install AAP managed/external PostgreSQL storage (``postgres_storage``, ``postgres_storage_size``, ``database_secret``) into ``aap_ocp_install_platform.platform_manifest_overrides.spec.database`` so ``spec.database.postgres_storage_class`` is set independently of Hub file/S3 storage (required nesting for ``infra.aap_utilities`` 3.5.0 document-root merge). Optional ``postgres_storage`` inherits General ``storage`` when blank; both blank leaves the Operator/cluster default unset (no invented class).
- bootstrap_generate_env_vars - Map preflight ``component_config.stig`` ``mode``, ``remediation_approved``, ``recovery_confirmed``, ``controls`` and ``allow_protected`` to ``vars_stig.yml``.
- bootstrap_generate_env_vars - OpenShift OIDC (``openshift`` option ``oauth_rhbk``) now works against an existing Keycloak when RHBK is not part of the run. ``openshift.oauth_rhbk`` supplies the hostname, realm, client ID, admin user, admin password and optional ``verify_ssl``. Generation writes ``vars_rhbk.yml`` and ``vault_rhbk.yml`` with the variables the ``ocp_oidc_auth`` role already reads. No Keycloak client is created or changed, and the admin password is written only to the vault file.
- bootstrap_generate_env_vars - add ``files/preflight_oidc.py``, run before any component vars are generated, so a preflight JSON that bypasses the form gets the same OIDC checks as the UI (a Keycloak client that was removed from the client list, a missing OpenShift or GitLab client ID, missing or conflicting OpenShift OIDC connection inputs). A blank client ID for Grafana, BookStack, NetBox, Quay, MinIO and Developer Hub means the default client from ``components_defaults.yml``; the Preflight UI resolves it the same way.
- bootstrap_generate_env_vars - with RHBK in the run, OpenShift OIDC inherits the RHBK hostname, realm and admin credentials. Values set under ``openshift.oauth_rhbk`` are written as the role's own ``ocp_oidc_auth_rhbk_*`` inputs, so RHBK's own variables are not rewritten.
- bootstrap_generate_env_vars - write ``ocp_rhbk_verify_ssl`` only when ``openshift.oauth_rhbk.verify_ssl`` is set in the preflight, and never remove an existing value. The default (verify) is applied by the role. The Preflight form defaults the option to on.
- bootstrap_generate_playbook_repo - The RHEL STIG hardening playbook now defaults ``stig_engine`` to ``cac`` and passes ``stig_mode``, ``stig_controls``, ``stig_remediation_approved``, ``stig_recovery_confirmed`` and ``stig_allow_protected`` to the role.
- gitlab_manage - Add day-2 GitLab API role and Contoller job templates to create/update/close issues, create/delete branches, create/block/remove users, and grant or revoke project membership roles.
- gitlab_manage - Add onboard validation, issue comment, and membership verification actions for GitLab-triggered AAP workflows.
- install_aap - After OpenShift install, run bounded post-install verification with ``kubernetes.core.k8s_info`` (and optional ``ansible.builtin.uri`` HTTPS probe). Discovers the live Gateway Route URL, checks Platform/Controller/Hub readiness, PostgreSQL StorageClass, and writes ``aap-install-verify-result.json`` for Preflight Bootstrap Console display. Does not use AAP Controller APIs, ``infra.aap_utilities``, or ``oc``/``kubectl``.
- keycloak_login_events_exporter - Correct the defaults comment (disabled by default). When false, skip management and leave an existing exporter in place.
- ocp_oidc_auth - ``ocp_oidc_auth_ca_pem`` (a PEM certificate) can be used as the trust anchor for the Keycloak calls, so a private CA is supported without turning verification off. A value that is not a PEM certificate stops the play with its own message.
- ocp_oidc_auth - when Keycloak TLS verification fails, say so and point to Preflight Step 2 → OAuth / RHBK to uncheck verification for a lab, or to keep verification on and configure a trusted CA for production. Unrelated login or network errors still use their own messages.
- plugins - Added the ``rhel_stig_cac_resolve`` and ``rhel_stig_cac_report`` modules and the ``rhel_stig_cac`` module utility.
- rhbk_client / overlay - Emit confidential OpenShift OIDC client defaults (standard flow, client-secret authenticator, no direct-grant/implicit unless requested).
- tls_trust_bundle - New filter plugin to extract CA trust PEMs from Kubernetes TLS Secret fields and PEM chains.

Breaking Changes / Porting Guide
--------------------------------

- bootstrap_controller - The GitLab, Grafana and RHBK standalone surveys no longer pre-fill ``redhat123``, and the BookStack admin password survey field is now required with no default. Re-run bootstrap so existing job templates pick up the new surveys.
- bootstrap_generate_env_vars - The overlay no longer writes a ``redhat123`` fallback for Grafana, GitLab (OpenShift), Quay admin, Quay S3 secret key or MinIO root password. Generation stops with a clear error when the password is missing. ACS Central now takes ``component_config.acs.admin_password``. ``component_vault.yml.j2`` emits empty values instead of ``redhat123``.
- bootstrap_generate_playbook_repo - GitLab and Quay playbook seeds no longer fall back to ``redhat123``.
- bootstrap_generate_playbook_repo - ``stig_engine=system_role`` now requires ``stig_remediation_approved`` and ``stig_recovery_confirmed`` because that engine always changes the host. The default engine moved from ``system_role`` to ``cac``.
- bootstrap_resolve_component - ``components_defaults.yml`` no longer ships default admin passwords for GitLab, Grafana, Quay, MinIO, Zabbix and ECK.
- install_gitlab, gitlab_install, install_grafana, grafana_install, install_rhbk, ocp_quay, ocp_minio, ocp_zabbix, ocp_acs, install_elastic - Removed the built-in default admin/root passwords (``redhat123`` and the ``changeme`` Keycloak fallback). A password must now be supplied in the bootstrap (preflight JSON or form). A run without one fails early with a message that names the variable and the preflight field. For ECK, the optional lab Kibana/ES superuser is simply not created when no ``install_elastic_eck_lab_password`` is set.
- ocp_oidc_auth - Keycloak TLS certificate verification is now on by default (``ocp_rhbk_verify_ssl`` unset or blank means verify). It was off by default before. An explicit ``ocp_rhbk_verify_ssl: false`` is still honored, so existing configurations that set it keep working. A Keycloak certificate from a private CA must now be trusted by the process running the role (for AAP, the execution environment) or given as ``ocp_oidc_auth_ca_pem``.
- rhel_stig_cac - Package installation moved to mode ``prepare``. Other modes fail with a clear message when OpenSCAP or the SCAP data stream is missing.
- rhel_stig_cac - ``rhel_stig_cac_remediate`` is retired. ``true`` fails the run with a message and changes nothing; use ``rhel_stig_cac_mode``. The preflight ``remediate`` key and the old survey question are no longer mapped, so existing exports run as audit until remediation is approved.

Security Fixes
--------------

- Removed well-known default administrator passwords from generated vault files, role defaults, playbook seeds and Controller surveys. Deployments created earlier with ``redhat123`` should have those passwords rotated.
- bootstrap_generate_env_vars - AAP and 389ds/dirsrv now fail generation when the admin/manager password is missing. Empty preflight secret fields no longer overwrite an existing non-empty vault value.
- gitlab_manage - All ``uri`` calls that send ``PRIVATE-TOKEN`` now set ``no_log: true`` so failed API tasks do not print the token in job output.
- install_rhbk / bootstrap_generate_env_vars - Removed ``changeme-db`` / ``change-me-db`` database password fallbacks. OpenShift RHBK requires ``db_password`` in preflight.
- ocp_oidc_auth - parse ``ocp_rhbk_verify_ssl`` strictly. Unrecognized values (``garbage``, ``tru``, ``flase``, unexpected numbers) stop the play before any Keycloak request. They are never passed through Ansible's ``bool`` filter, which would have treated them as false and silently disabled verification. The same rule is applied by ``bootstrap_generate_env_vars`` (preflight validator), the Preflight UI and the Preflight server.
- ocp_oidc_auth - verify the Keycloak certificate for the admin login, client lookup and client-secret read, for Keycloak installed by ADO and for an existing external Keycloak. When the certificate is not trusted the play stops with a clear message instead of continuing unverified.
- ocp_zabbix / bootstrap_generate_env_vars - Zabbix vault seeds no longer emit ``zabbix`` / ``zabbixpass`` / ``rootpass123!``. Overlay and the role refuse the upstream Admin default ``zabbix``.

Bugfixes
--------

- ansible-lint now checks role defaults, vars, meta, files, and the bootstrap_controller htpasswd and iSCSI task files. Molecule, changelog data, and generated Controller job templates, workflows, and playbook seeds stay excluded. Published role variable names are not required to repeat the full role name. Placeholder role metadata, the ``satellite_content_view`` Galaxy tag, and the Synology CSI manifest indentation were corrected so that lint run passes.
- bookstack_openshift - Retrieve the Keycloak client secret before BookStack OIDC is applied when ``bookstack_oidc_client_secret`` is empty. An explicit secret is preserved. Retrieval is allowed for unmanaged clients. An empty confidential-client secret fails the job and is not written to the BookStack Secret.
- bookstack_openshift - Reuse an existing ``bookstack-app`` OIDC secret only when ``oidc-client-id`` matches ``bookstack_oidc_client_id``. A previous client's secret is not applied after a client ID change.
- bootstrap_controller - Add ``provision_openshift_virt_ssh_public_key``, ``provision_openshift_virt_network_mode``, and ``provision_openshift_virt_multus_nad_name`` to the Provision OpenShift Virt VM job-template survey so Contoller keeps those values on launch (undeclared extra vars were dropped, leaving cloud-init without an SSH key).
- bootstrap_controller - Defer HTPasswd / registry / NFS / iSCSI cluster prep until after playbook generation so a prep failure cannot leave a stale ``component-run-plan.json`` from a prior selection.
- bootstrap_controller - Pass vault HTPasswd users into ocp_htpasswd_admin through a separate fact so include_role still receives the caller list without a self-referential template.
- bootstrap_controller - Resolve NFS test namespace/PVC/size into distinct ``bootstrap_controller_nfs_csi_*`` facts before ``include_role`` so role vars are never templated as ``… | default(ocp_nfs_storage_test_namespace)`` (Ansible recursive loop).
- bootstrap_controller - an empty job-template selection no longer copies every ``files/job_templates/*.jt.yml``. Overwrite all / Grafana-only runs were applying the leftover full catalog (100+ JTs) because Controller apply loads every file in ``configs/job_templates``.
- bootstrap_controller - do not fail AAP 2.5+ org-prefix template verification when no job or workflow templates were generated. A skipped lookup still registered as defined, so Hub force-update of ``infra.automation_development_office`` (Overwrite all, OpenShift with no apps, or AAP-tabs-only) failed after a successful promote to ``validated``.
- bootstrap_controller / bootstrap_generate_playbook_repo - STIG profile survey default is ``Match host OS`` so RHEL 8/9/10 inventories select content from the target host major version instead of always RHEL 9.
- bootstrap_generate_env_vars - Always rebuild generated ``rhbk_clients`` from the current preflight client list. Missing or empty lists drop seed and retained rows so unmanaged and MinIO clients cannot keep being provisioned by Deploy RHBK Client.
- bootstrap_generate_env_vars - Build and merge ``ldap_config`` without empty-string wipe of ``connectionUrl`` / ``bindDn``; seed FreeIPA ``ldap_group_config`` when missing.
- bootstrap_generate_env_vars - Derive the OpenShift Keycloak redirect URI from ``openshift.oauth_rhbk.idp_name`` (default ``Keycloak``) instead of a hardcoded ``/oauth2callback/Keycloak/*`` path. Managed OpenShift client rows in ``rhbk_clients`` are rewritten to match. Externally managed clients are not updated in Keycloak; the required callback is written as ``openshift_oidc_auth.openshift_oauth_redirect_uri``.
- bootstrap_generate_env_vars - Document that Hub file StorageClass inheritance and overrides still apply when Minimal Footprint is enabled.
- bootstrap_generate_env_vars - Emit ``minio_oidc_config_url`` into ``vars_minio.yml`` from Preflight Keycloak host and realm.
- bootstrap_generate_env_vars - MinIO OIDC defaults ``keycloak_verify_ssl`` / ``rhbk_verify_ssl`` to false when unset, always writes the MinIO-scoped value into ``vars_minio.yml``, and no longer sets ``ocp_rhbk_verify_ssl`` from the MinIO path so OpenShift OIDC TLS settings are not overwritten.
- bootstrap_generate_env_vars - Nest Install AAP ``platform_manifest_overrides`` database settings under ``spec.database`` so ``infra.aap_utilities`` 3.5.0 ``aap_ocp_install`` root-level combine places PostgreSQL StorageClass and capacity on the AnsibleAutomationPlatform CR (AAP Operator 2.7 CRD). A bare ``{database: ...}`` was previously applied as a sibling of ``spec`` and pruned, leaving Operator defaults (for example 8Gi PVC).
- bootstrap_generate_env_vars - OpenShift OIDC no longer falls back to the first Keycloak client (``component_config.rhbk.client``) or an invented ``Openshift<Env>`` name. The client comes from ``openshift.oauth_rhbk.client_id``, ``component_config.rhbk.openshift_oidc_client_id`` or an OpenShift-specific row in ``component_config.rhbk.clients``. When ``oauth_rhbk`` is selected and none resolves, generation fails with a clear error (also for an external Keycloak). An explicit ``openshift.oauth_rhbk.client_id`` is no longer overwritten by another client, and stale ``openshift_oidc_client_id`` values from earlier runs are removed when OpenShift OIDC is not requested.
- bootstrap_generate_env_vars - Preserve an existing OpenShift OIDC ``mapping_method`` (``claim`` / ``lookup`` / ``add``) on regeneration unless Preflight sets it explicitly. New configurations still default to ``add``.
- bootstrap_generate_env_vars - Preserve user-managed ``rhbk_clients`` across regeneration. ADO-managed rows are tagged with ``ado_owner`` and dropped from ``group_vars`` only when intentionally removed; Deploy RHBK Client never deletes Keycloak clients merely because they were omitted.
- bootstrap_generate_env_vars - Publish ``bootstrap_controller_update_default_ingress`` and ``bootstrap_controller_cert_manager_explicit`` from preflight so Contoller and playbook gates work in AAP and No-AAP modes.
- bootstrap_generate_env_vars - Refresh ``infra_config_vars.yml`` host/api_host from preflight ``openshift`` whenever the API host is set, including Virt-only selections. Previously ``force=false`` left a stale empty host after an earlier generate, and the overlay skipped OpenShift connection updates unless the OpenShift platform group was selected.
- bootstrap_generate_env_vars - Register the OpenShift Keycloak redirect URI as the exact oauth-server callback ``https://oauth-openshift.<apps_domain>/oauth2callback/<idp_name>``. A trailing ``/*`` does not match OpenShift's live redirect.
- bootstrap_generate_env_vars - Resolve Developer Hub ``dev_hub_keycloak_client_id`` from canonical ``keycloak_client_id``, with leftover ``oidc_client_id`` as compatibility fallback.
- bootstrap_generate_env_vars - Stop putting a GitLab Keycloak client in generated ``rhbk_clients`` when GitLab is selected. No GitLab OIDC role consumes that client. Existing clients and preflight rows are not deleted.
- bootstrap_generate_env_vars - Write MinIO ``minio_oidc_client_id`` from Preflight ``oidc_client_id`` (then nested ``oidc.client_id``) so a custom client ID reaches the role instead of being ignored.
- bootstrap_generate_env_vars - ``minimal_footprint`` no longer forces Hub/EDA off when Preflight explicitly sets ``install_hub`` / ``install_eda``.
- bootstrap_generate_env_vars - do not write the preflight UI bookkeeping key ``component_config.rhbk.clients_dismissed`` (Keycloak clients the operator removed in the form) into generated ``vars_rhbk.yml``. Removed clients no longer appear anywhere in generated group_vars.
- bootstrap_generate_env_vars - drop the lab default realm ``rhlab`` for ``openshift.oauth_rhbk.realm``. An empty realm inherits the RHBK realm, or must be set for an existing Keycloak.
- bootstrap_generate_env_vars - reject ``http://``, ``https://``, or a trailing ``/`` in ``openshift.oauth_rhbk.keycloak_hostname``. The field is the Keycloak route host only. The Preflight OAuth/RHBK tab shows the same error.
- bootstrap_generate_env_vars - selecting only the RHBK Client option no longer generates Deploy RHBK, client scopes, or the login-events exporter. Install is a separate option, same pattern as Grafana.
- bootstrap_generate_env_vars - the OpenShift OIDC settings are applied after the RHBK component pass. Before, an explicit realm, hostname, mapping method or scopes under ``openshift.oauth_rhbk`` were overwritten by the later RHBK pass, and ``rhbk_client`` was set to the OpenShift client.
- bootstrap_generate_env_vars - when RHBK is in the run, OpenShift OIDC inherits Keycloak hostname, realm, and admin credentials from the RHBK component. Leftover ``openshift.oauth_rhbk`` connection overrides are ignored so they cannot silently point OAuth at a different Keycloak. Client-only and other existing-Keycloak operations require ``component_config.rhbk.realm``; overlay no longer invents ``Dev`` or ``rhlab``.
- bootstrap_generate_env_vars - write the RHBK admin user from the preflight into ``vault_rhbk.yml`` as well as ``vars_rhbk.yml``. The vault template pins ``admin`` and loads after the vars file, so a non-default RHBK admin user was paired with its own password under the user name ``admin``.
- bootstrap_generate_env_vars / bootstrap_controller - Pin the dedicated NFS test PVC name/namespace from preflight so stale ``synology-nfs-pvc`` defaults cannot be reintroduced.
- bootstrap_generate_env_vars / grafana_install - Preserve explicit ``grafana.oidc.enabled: false``. Overlay no longer forces Grafana OIDC on, omits the Grafana client from ``rhbk_clients``, and does not generate the Grafana OIDC job template. The Grafana OIDC role skips Keycloak secret retrieval and CR patch when OIDC is disabled.
- bootstrap_generate_env_vars / preflight_oidc - Match the OpenShift OAuth client by exact configured id, ``source: openshift``, or legacy exact ``openshift-prod`` only. Remove ``startswith("openshift")`` so unrelated clients such as ``openshift-gitops`` are never rewritten.
- bootstrap_generate_playbook_repo - An empty ``selected_components`` list no longer dumps the full playbook catalog. Galaxy / AAP-tabs-only runs generate no OpenShift or RHEL playbooks unless a platform is selected.
- bootstrap_generate_playbook_repo - Keep the default-ingress playbook when ``update_default_ingress`` is set in preflight even if ``aap_config_vars.yml`` is skipped (No-AAP). Ingress-only selection no longer keeps Deploy cert-manager as a runnable playbook; explicit Certificate Manager selection is required.
- bootstrap_generate_playbook_repo - generated ``ansible.cfg`` sets ``display_skipped_hosts = False`` so Controller and CLI recaps are not flooded with skipped tasks. Set ``ANSIBLE_DISPLAY_SKIPPED_HOSTS=true`` to see them while debugging.
- bootstrap_generate_playbook_repo - the ``ado-configure-oauth-with-rhbk-bootstrap`` playbook no longer defaults ``keycloak_client_id`` to ``rhbk_client`` (the first Keycloak client).
- bootstrap_generate_playbook_repo - the client-scopes playbook is tagged ``rhbk_client_scopes`` so a client-only run does not seed that playbook.
- galaxy.yml / requirements.txt - Keep CI, tests, Molecule, and backup files out of the built collection, and remove the tracked ``CHANGELOG.rst.bak``. Declare PyYAML, kubernetes, and tzdata for ansible-builder. ``requirements.txt``, ``bindep.txt``, ``changelogs/fragments/``, and ``extensions/eda`` stay in the artifact.
- gitlab_install - on ``state=present``, force-delete GitLab pods that are Terminating on NotReady or unreachable nodes so PostgreSQL and webservice can reschedule. A dead worker previously left GitLab down until those pods were deleted by hand. Disable with ``gitlab_install_recover_stuck_pods=false``.
- gitlab_manage - Member lookups use ``/members/all/`` so inherited group access is detected before a duplicate add. Direct membership is still required to update or remove.
- gitlab_manage - User block accepts GitLab ``403`` (already blocked). Block/delete refuse a missing username instead of succeeding silently.
- gitlab_manage - ``issue_create`` no longer upserts an existing title; ``issue_update`` no longer creates a missing issue. Issue search filters to an exact title match, and labels/assignees are sent when set.
- grafana_install - Prefer ``oidc.verify_ssl`` / ``oidc.ca_pem`` (and ``grafana_install_oidc_*``) over ``ocp_rhbk_verify_ssl`` for Grafana OIDC TLS. Private CA keeps verification on via ConfigMap ``grafana-oidc-ca`` and ``tls_client_ca``. The role json-patches the Grafana CR to mount that ConfigMap at ``/etc/grafana/oidc-ca`` on the ``grafana`` container without replacing existing volumes or mounts (grafana-operator v5).
- grafana_install - collect Grafana CR containers with one-line Jinja hops. Nested folded ``{{ ((((x).spec | default({})).deployment)) }}`` parsed on ansible-core 2.15 (Preflight pod) but raised ``unexpected ')'`` on ansible-core 2.16 in AAP ``ee-supported-rhel9``.
- grafana_install / bootstrap_generate_env_vars - Preflight Grafana Replicas now writes ``grafana_install_replicas`` onto the Grafana CR ``spec.deployment.spec.replicas``.
- grafana_install / bootstrap_generate_env_vars - when RHBK is in the run, Grafana OIDC inherits Keycloak hostname and realm from the RHBK component (same connection as Client and OpenShift OAuth). Leftover ``ocp_rhbk_hostname`` / Grafana issuer values are ignored unless the issuer was typed as a manual override. Overlay no longer invents ``Dev`` or ``rhlab``. The play prints the effective hostname, realm, and client ID before contacting Keycloak. Keycloak TLS verification follows ``ocp_rhbk_verify_ssl`` (on by default). Mapping method is OpenShift-only.
- grafana_install / bootstrap_generate_playbook_repo - Grafana ``state=absent`` now deletes the Grafana CR, route, and postgres, waits until the CR is gone, then removes the operator and namespace. The previous order deleted the namespace first, so Grafana stayed ``Terminating`` and ``ocp_namespace`` failed with advanced cleanup off.
- install_aap - Fix ansible-test sanity failures in ``aap_ocp_verify_assess.py``: drop non-module shebang (script is invoked via ``python3``) and split ``assess`` helpers so McCabe complexity stays within pylint limits.
- keycloak_login_events_exporter - default off. The exporter is optional Keycloak login/logout monitoring; its playbook and job template are generated only when enabled.
- ocp_absent_cleanup - Document the eight cleanup filters so ``ansible-doc --type filter`` can build Automation Hub import docs. Each filter documents its real arguments.
- ocp_minio - Honor ``create_client: false`` so the MinIO OIDC playbook does not create, update, or add mappers to an externally managed Keycloak client. Overlay omits that client from ``rhbk_clients`` so Deploy RHBK Client cannot double-provision it when ADO does manage the client.
- ocp_minio - Patch MinIO OIDC onto the live Deployment without JSON merge replacing the ``containers`` array, which dropped image, mounts, probes, and resources (``Deployment.apps is invalid``).
- ocp_minio - Treat empty ``minio_oidc_config_url`` as unset and derive the OpenID discovery URL from issuer or Keycloak hostname/realm so ``MINIO_IDENTITY_OPENID_CONFIG_URL`` is never written blank (MinIO ``unexpected scheme found``).
- ocp_minio / bootstrap_generate_env_vars - MinIO OIDC can use an existing Keycloak without selecting the RHBK component. Preflight collects Keycloak hostname, realm, and admin credentials on the MinIO form when RHBK is not in the run; overlay writes them for ``rhbk_client``. When RHBK is selected, those connection settings are inherited and not duplicated. Clearer assert when admin credentials are still missing.
- ocp_namespace - after ``state=absent``, wait until the Namespace is gone using the existing Terminating retries instead of a three-second pause.
- ocp_nfs_storage - Report driver install, StorageClass, test namespace, and test PVC Bound status independently; fail Bootstrap when required NFS validation does not succeed (does not patch or delete existing lab PVCs).
- ocp_nfs_storage - Support ``auto`` NFS version (omit ``nfsvers`` mount option). Look up an existing StorageClass and fail clearly when nfsvers conflicts instead of silently changing mountOptions.
- ocp_nfs_storage - Use dedicated ``ado-nfs-csi-test`` / ``ado-nfs-csi-test-pvc`` for optional validation. Look up the claim before apply; if it exists with a different StorageClass, fail clearly and never patch or delete the bound PVC (including lab ``synology-nfs-pvc``).
- ocp_oidc_auth - Accept YAML boolean ``true``/``false`` for ``ocp_rhbk_verify_ssl`` on Ansible 2.15.
- ocp_oidc_auth - Allow publicly trusted Keycloak without ``openID.ca``. Do not require a CA ConfigMap when the trust store is empty. Never use the cluster ingress CA for external Keycloak; ingress CA is opt-in for in-cluster Keycloak that uses the default ingress cert.
- ocp_oidc_auth - Build OpenShift oauth-server CA ConfigMap from the same discovered CA material; never treat a leaf-only ``tls.crt`` as a trust anchor.
- ocp_oidc_auth - Discover Keycloak CA trust (IdM bundle, TLS Secret ``ca.crt`` / ``tls.crt`` intermediates, cert-manager issuer ACME ``caBundle``, then ingress CA) before client-secret API calls so cert-manager / IdM ACME installs verify with ``validate_certs`` still enabled.
- ocp_oidc_auth - OpenShift OIDC mapping method now defaults to ``add``. ``claim`` fails with ``Could not create user`` when that username already exists from htpasswd. An explicit ``claim`` or ``lookup`` is still honored.
- ocp_oidc_auth - build the Keycloak REST client-secret URL on one line. The folded YAML put a space in the path, so the REST fallback (used when the ``keycloak_clientsecret_info`` module returns no secret) could never succeed.
- ocp_oidc_auth - pass ``true``/``false`` (not Jinja ``True``/``False``) to Keycloak ``validate_certs``. A non-empty string is a CA path for the HTTPS library; the Preflight checkbox still defaults to verify.
- ocp_oidc_auth - when Keycloak returns ``Realm not found``, fail with ``Keycloak realm '<realm>' does not exist`` instead of a permissions error. The role still does not create realms.
- ocp_oidc_auth - when ``rhbk_hostname`` / ``rhbk_realm`` are set, leftover ``ocp_oidc_auth_rhbk_*`` overrides are ignored so OAuth uses the same Keycloak as ``rhbk_client``. The play prints the effective hostname, realm and client ID before contacting Keycloak.
- ocp_oidc_auth - when the existing Keycloak client's secret cannot be read, fail with a specific message (admin login failed, account may not list clients or read the secret, client not found, client has no secret) instead of a message hidden by ``no_log``. Nothing is created or changed in Keycloak or OpenShift.
- ocp_quay - Read the live Quay Deployment with kubernetes.core.k8s_info before replacing a duplicate OIDC CA volume, and fail when that Deployment is missing.
- ocp_virtualization - For ``instance_type=custom``, set KubeVirt CPU topology as ``sockets``/``cores``/``threads`` (default sockets from ``cpu_cores``, cores=1, threads=1) so preferences such as ``rhel.9`` pass admission instead of rejecting 0-socket VMs.
- ocp_virtualization - Lookup Multus NAD before create; skip when present so kubernetes.core.k8s does not PATCH ``spec.config`` into a non-string object (CRD 422).
- rhbk_client - On Keycloak client create/update failure, emit a non-secret failure category (tls/auth/not-found/unreachable/api) so Preflight and Contoller logs remain actionable while ``no_log`` still hides credentials and API response bodies.
- rhbk_client - prints the effective Keycloak hostname, realm and client ID before create or update, and fails clearly when those inputs are missing.
- rhbk_manage_federation - Stop reporting LDAP federation success when Connection URL or Bind DN are blank; assemble ``ldap_config`` from Preflight ``federation_*`` aliases, apply FreeIPA attribute defaults (``ipaUniqueID``, subtree search), and validate with Keycloak ``testLDAPConnection`` before success.
- rhbk_realm - Probe master-realm admin token endpoint with retries before realm create so token read timeouts are diagnosed separately from LDAP failures.
- rhbk_setup_mapper - Update existing LDAP group mapper configuration instead of skipping when the mapper already exists; verify mapper presence after apply.
- rhel_stig_cac - OpenSCAP ``notchecked`` is reported as ``not_evaluated`` (not ``skipped``) so audit summaries do not treat unevaluated controls as skipped passes.
- rhel_stig_cac_resolve - Unmatched ``allow_protected`` entries fail the run instead of being silently ignored.
- roles - Set ``min_ansible_version`` to ``2.17.0`` so role metadata matches ``meta/runtime.yml`` ``requires_ansible``. Role READMEs that still named an older Ansible minimum now say 2.17.0.

Documentation Changes
---------------------

- README - Add Requirements and Support sections. Lead install instructions with Red Hat Ansible Automation Hub, then Ansible Galaxy and a git install.
- bootstrap_controller / bootstrap_generate_playbook_repo - Replace the remaining live ``infra.ado`` names with ``infra.automation_development_office`` in the Hub publish task title and the generated playbook-repo README. Historical changelog text is unchanged.
- ocp_minio - Document empty OpenID discovery URL / unexpected scheme failure.
- ocp_minio - Document the OIDC Deployment patch failure and safe recovery (rerun Configure MinIO OIDC after collection rebuild; do not recreate PVC).
- ocp_oidc_auth - Document automatic Keycloak TLS trust discovery for cert-manager and externally managed Keycloak.

v2.1.2
======

Minor Changes
-------------

- bootstrap - Wired optional ``cve_analyzer`` component: thin Contoller playbook seed, per-action job templates, dedicated CVE Analyzer workflow (fetch → posture → metrics), ``components_defaults``, and ``vars_cve_analyzer`` / ``vault_cve_analyzer`` generation. Workflow is separate from ACS report and OpenShift deploy workflows. Preflight UI fields and ``send_report`` remain deferred.
- bootstrap_controller - Publish RHACS Posture and Full Workflow job templates now survey ``cve_analyzer_vuln_dashboard_uid``, ``cve_analyzer_vuln_dashboard_title``, and ``cve_analyzer_phase0_publish_only`` so Contoller accepts Phase 0 overrides (undeclared extra_vars were previously stripped and fell through to production ``ado-rhacs-vuln-posture``).
- collection - Bump version to 2.1.2 so AAP/Hub consumers pick up filter-contract and Phase 0 publish-safety fixes without same-version cache collisions from 2.1.1 republishes.
- cve_analyzer - Add standalone ``repair_posture_metrics`` action (modes ``repair`` / ``verify``) to create or check the Findings over time scrape stack without ACS export or Grafana dashboard overwrite; supports durable ``cve_analyzer_metrics_input_dir`` for Contoller jobs that do not share ``/tmp``.
- cve_analyzer - Added ``infra.automation_development_office.cve_analyzer`` from the lab CVE Analyzer package. Action dispatcher supports ``fetch_export``, ``pipeline``, ``publish_grafana``, ``publish_rhacs_posture``, ``publish_metrics``, ``cve_intel``, ``full``, and a new compound ``enrichment`` action (fetch → enrichment → triage Grafana → RHACS posture in one timing session). Enrichment uses a per-invocation ``cve_analyzer_effective_run_enrichment`` flag and does not mutate caller ``cve_analyzer_run_enrichment``. Playbook-shell checks (env, URLs, banner/recap) live in role tasks so future bootstrap seeds stay thin. Phase 0 UID allowlisting and production ``ado-rhacs-vuln-posture`` protections are preserved. Contoller JT / workflow / Preflight wiring and ``send_report`` are deferred.
- cve_analyzer - Before overwriting a Grafana posture dashboard, GET the existing JSON and write it under ``cve_analyzer_grafana_dashboard_backup_dir/<uid>/`` (persistent path, not Contoller EE ``/tmp``). Missing dashboards (HTTP 404) skip backup; backup failure refuses publish. Credentials are never stored in backup files.
- cve_analyzer - Embed ``builder-<version>-<sha8>`` fingerprint in RHACS posture dashboard tags and Contoller job logs so same-version Hub/Contoller delivery can be audited.
- cve_analyzer - Optional same-job scrubbed CSV retention after Dashboard Build (cve_analyzer_scrubbed_csv_retention_*): durable dir plus validation-meta.json with Contoller job id, SHA256, row count, builder fingerprint, and dashboard UID. Default off so existing schedules are unchanged; when enabled, retention failures fail the job visibly. Never stores finding rows in Contoller logs or Git.

Breaking Changes / Porting Guide
--------------------------------

- ocp_absent_cleanup - ``ocp_absent_cleanup_sweep_olm``, ``ocp_absent_cleanup_sweep_workloads``, and ``ocp_absent_cleanup_finalize`` now default to ``false``. Callers that still want those actions must set the matching authorize flags. Subscription absent sets a package prefix only. Cert-manager uninstall sets that prefix plus a Deployment allowlist, and does not finalize namespaces.
- ocp_namespace - ``ocp_namespace_absent_sweep_olm`` and ``ocp_namespace_absent_sweep_workloads`` now default to ``false``. ``ocp_absent_cleanup`` runs only on ``state=absent`` when ``ocp_namespace_advanced_cleanup`` is true and at least one of sweep OLM, sweep workloads, or namespace finalize is also true. ``state=present`` does not run that cleanup, including when the namespace is ``Terminating``.

Security Fixes
--------------

- cert-manager uninstall - Workload cleanup is limited to the cert-manager controller, cainjector, webhook, and operator-controller Deployments. Unfiltered Pod deletion and namespace ``/finalize`` are off. CSV cleanup uses the ``cert-manager-operator`` package prefix.
- ocp_absent_cleanup - CSV and InstallPlan deletion requires ``ocp_absent_cleanup_authorize_csv_delete``. An empty name filter no longer selects every CSV; unfiltered deletion also requires ``ocp_absent_cleanup_authorize_unfiltered_csv_delete``. OLM copied CSVs (label ``olm.copiedFrom``, or ``olm.operatorNamespace`` pointing at another namespace) are skipped unless ``ocp_absent_cleanup_delete_copied_csvs`` is true. CSV finalizers are stripped only when ``ocp_absent_cleanup_strip_csv_finalizers`` is true and only for CSVs already selected in that namespace.
- ocp_namespace - ``state=absent`` deletes only the requested Namespace. It no longer deletes ClusterServiceVersions, strips CSV finalizers, or sweeps Deployments and Pods. Platform namespaces, including ``openshift-operators``, are refused. A stuck namespace is reported and the role stops.
- ocp_operator_subscription - Uninstall matches an exact CSV name or ``<package>.<version>`` only. A substring such as ``operator`` no longer selects other operators. Each selected CSV is asserted before deletion. InstallPlans are removed only when every referenced CSV matches that same package.

Bugfixes
--------

- bootstrap_controller - Hub pulp collection-version lookup uses ``automation_development_office`` (not legacy ``ado``) so staging→validated promote succeeds after rename.
- bootstrap_controller - treat Hub publish as complete only when the version is in the destination repo (usually validated). If it already exists on published/rh-certified (e.g. ``kubernetes.core`` 6.6.0), copy it into the destination instead of skipping — Contoller Galaxy creds search validated first.
- bootstrap_controller / bootstrap_generate_playbook_repo - publish ``redhat.openshift``, ``redhat.satellite``, ``redhat.rhel_idm``, and ``redhat.rhel_system_roles`` into Hub ``rh-certified`` (not validated). Never create the reserved ``redhat`` namespace; upload only when it already exists so Contoller project sync can resolve those collections.
- bootstrap_generate_env_vars - Derive ``acs_central_url`` / ``grafana_url`` for ``cve_analyzer`` from ACS/Grafana hostnames when explicit URLs are unset.
- bootstrap_generate_playbook_repo - add ``ansible.eda`` to the preflight Hub publish / Contoller requirements manifest (required by ``infra.aap_configuration``).
- bootstrap_generate_playbook_repo - stop writing ``version:`` into generated ``collections/requirements.yml`` (including auto-pin from the staged ``infra-automation_development_office-*.tar.gz`` name). Contoller project sync installs unpinned Hub collection names so LooseVersion is not fed a tarball filename.
- cve_analyzer - Aligned RHACS posture dashboard title to ``RHACS Vulnerability Posture (ADO)`` across static samples and Grafana seed JSON that share UID ``ado-rhacs-vuln-posture``. Publish now refuses empty/invalid UIDs, verifies Grafana response UID, and asserts title after publish so repeated runs update the same board instead of drifting names or accepting a random Grafana UID.
- cve_analyzer - Create ``cve_intel/`` under the data dir before staging intelligence panel scripts (copy no longer fails on missing destination).
- cve_analyzer - Detail panel (id 90) uses a ``SourceAll`` sentinel for Source=All instead of doubling every drilldown row, so Full posture JSON stays under Grafana's 16 MB publish limit (HTTP 413).
- cve_analyzer - Fail closed before Grafana writes: require an explicit dashboard UID (no silent fall-through to ``ado-rhacs-vuln-posture``), default ``cve_analyzer_phase0_publish_only`` to true, and require ``cve_analyzer_allow_production_publish`` (derived from Refuse production=false) before any production UID/alias overwrite. Re-check the publish UID list immediately before the Grafana API call.
- cve_analyzer - Findings by namespace now honors Component, SRE managed, and Finding age (filter component×ownership slices, then roll up). SRE-managed OpenShift bar chart keeps a Category string field so empty filters no longer show "Bar charts require a string or time field".
- cve_analyzer - Findings over time metrics publish creates the missing ConfigMap/Deployment/Service/ServiceMonitor scrape stack (via ``publish_ns_metrics`` / ``ensure_ns_metrics_workload``) instead of failing when the ConfigMap is absent; durable ``cve_posture.prom`` ConfigMap handoff plus scrubbed-CSV rebuild covers Contoller jobs that do not share ``/tmp``; Prometheus datasource UID resolves explicitly or only when Grafana has a single Prometheus datasource; ``METRICS_FAILED`` fails the Contoller job (no silent SUCCESS).
- cve_analyzer - Findings over time metrics publish now creates the scrape stack (ConfigMap, Deployment, Service, ServiceMonitor) when missing instead of failing solely because the ConfigMap was absent. Posture reuses ``publish_ns_metrics.yml``. Required ``METRICS_FAILED`` statuses fail the Contoller job before Grafana publish so an updated dashboard cannot ship with empty trend panels. Empty ``cve_analyzer_prometheus_datasource_uid`` resolves from Grafana (exactly one Prometheus datasource) or fails when zero/many exist. Cross-job handoff stores ``cve_posture.prom`` on the ConfigMap so workflow Metrics nodes do not need shared ``/tmp``. Merge replaces prior ``cve_posture_findings*`` families (no duplicate series).
- cve_analyzer - Findings-over-time panels aggregate ``last_over_time(cve_posture_findings*[1d])`` as per-pod sums then a median across pods (``quantile by (severity) (0.5, sum by (severity, pod) (…))``). That removes stale-pod and double-publish inflation while preserving multi-cluster / multi-namespace totals inside each scrape. Metric names, job, and stored Prometheus samples are unchanged.
- cve_analyzer - Grafana dashboard existence probe uses ``/api/search?dashboardUIDs=`` with a Basic auth header (not ``uri`` ``password=``) and streams full JSON backups via ``get_url``, avoiding false HTTP 0 from censored uri results and multi‑MB dashboard bodies.
- cve_analyzer - Phase 0 RHACS dashboard filter contract: Source is a multiselect like other toolbar filters (``allValue`` stays All-sources only to avoid KPI double-count); Simple view honors Cluster/Source/ Namespace/Finding age; SRE-managed OpenShift cluster-wide panels honor Cluster and Source while still ignoring Namespace; component/image/ ownership/remediation/over-30 tables carry Source slices; Component and SRE managed are multiselect. Findings-over-time filterable keeps cluster/namespace/severity only — Source/Age/Component/SRE remain unsupported until Prometheus labels exist. Legacy all-cluster trend stays filter-independent. CVE-by-age OpenShift panels remain full age distributions (Finding age toolbar does not apply).
- cve_analyzer - Production posture UID ``ado-rhacs-vuln-posture`` again ships both Findings-over-time panels (filterable Panel 11 + legacy all-cluster Panel 12) and sets Cluster/Namespace ``allValue`` to ``name1|name2|…|__ALL__`` so Total/Critical/Important/Moderate/Low/Fixable KPIs match the scrubbed CSV when All is selected (bare ``__ALL__`` left additive KPIs at zero while Unique CVEs still worked).
- cve_analyzer - RH+NRS Source multi-select emits Unique rollups for every Age key (including individual ages), not only ``Age=__ALL__``.
- cve_analyzer - RHACS posture publish no longer silently falls back to a static sample dashboard after Dashboard Build failure; Contoller fails with the captured builder error, skips Grafana overwrite without a live build, verifies dashboard UID/title via the Grafana API after publish, and avoids recursive templating of ``cve_analyzer_require_posture_metrics`` in ``publish_ns_metrics``. Production UID ``ado-rhacs-vuln-posture`` remains protected from Lite/compare.
- cve_analyzer - SRE-managed OpenShift bar chart keeps the ``Category`` string field after groupBy (fixes blank panel ``Bar charts require a string or time field``).
- cve_analyzer - Severity toolbar removed (trend always shows all severities; hidden var kept for Detail drills).
- cve_analyzer - Source dropdown no longer lists redundant ``All sources`` beside Grafana All; All maps to the All-sources slice via ``allValue``.
- cve_analyzer - Top KPI cards, Remediation Paths, and the OCP bar honor SRE managed (Ownership dimension).
- cve_analyzer - Top KPI stat cards no longer sum hierarchical ``namespace_rollups`` together with per-namespace slices under Phase 1 Cluster/Namespace All filters (``name|…|__ALL__``), which inflated Total findings ~4× versus the older dashboard on the same CSV. Additive KPIs use age slices plus all-ages per real cluster+namespace only; Unique CVEs keeps the grand-total rollup.
- cve_analyzer - Trim Phase 0 RHACS dashboard JSON under Grafana's 16 MiB publish limit by capping Detail rows at 16000 while keeping Unique KPI equal-key rollups (including combined-age set unions) under the size budget.
- cve_analyzer - Unique CVE combined Finding age (Over 14 / Over 30 / multi-select) now uses exact CVE set unions. Grafana Unique Age filter is equal-key (not regex) so bucket Uniques are never summed. Unsupported age multis show ``n/a``.
- cve_analyzer - Unique CVEs KPI includes per Finding-age cross-cluster rollups so the card stays populated when Finding age is not All (previously only ``__ALL__`` ages, which blanked the panel).
- cve_analyzer - Unique CVEs KPI now uses exact COUNT(DISTINCT CVE) rollups keyed by Source/Cluster/Ownership (``__ALL__`` + supported multi-select unions) instead of summing overlapping ownership/source rows; coordinated ``sre`` ``allValue=__ALL__`` with OwnershipAll on additive KPIs, Panel 16, and remediation tables.
- cve_analyzer - When ``cve_analyzer_phase0_publish_only`` is true, refuse production UID/aliases before Grafana publish and log the effective UID/title for launch verification.
- grafana_install - build the Grafana readinessProbe via ``from_yaml`` so ``timeoutSeconds`` and ``failureThreshold`` stay integers. Templated ``| int`` values were still strings and the Grafana CR rejected the patch with HTTP 422.
- grafana_install - fix unbalanced parentheses in the Grafana CR container collect expression so set_fact no longer fails with ``unexpected ')'``.
- grafana_install - resolve the Grafana container index with list ``.index('grafana')`` instead of the Jinja ``| index`` filter, which is not available on Contoller / stock EEs.
- ocp_htpasswd_admin - use ``ado.infra/htpasswd-synced-at`` for the oauth-openshift rollout annotation. The previous ``infra.automation_development_office/...`` prefix is invalid for Kubernetes (underscores are not allowed in annotation prefixes).
- ocp_oidc_auth / satellite_oidc - soft-fail ``keycloak_clientsecret_info`` so the REST client-secret fallback still runs when Contoller EEs lack the Keycloak module/redirect or the module login fails (``no_log`` previously hid a hard failure with no fallback).
- ocp_wait_operator - replace ``json_query`` with native Jinja filters when waiting for Operator CSV ``Succeeded``. Contoller/stock EEs often lack ``jmespath``, which made the wait fail with a filter install error instead of polling for the CSV.
- rhbk / ocp_oidc_auth / satellite_oidc - keep Keycloak task FQCNs as ``community.general.keycloak_*`` (Contoller-compatible) and depend on ``middleware_automation.keycloak`` so community.general 14+ redirects and ansible-lint ``syntax-check`` can resolve the modules.

Documentation Changes
---------------------

- cve_analyzer - Document Phase 0 rename + filter validation procedure (collection 2.1.2 → AAP → Phase 0 only).
- cve_analyzer - Document Unique CVE age set-unions, severity Unknown gap, Detail 16k / 16 MiB headroom, Hub/Contoller 2.1.2 fingerprint delivery, and Gate 2 CSV-to-dashboard validation via retained scrubbed CSV.
- cve_analyzer - Document dashboard size headroom as a pre-production gate alongside Unique CVE live verification.
- cve_analyzer - Documented 27-panel filter coverage matrix and Prom metric label gaps in ``files/tests/test_filter_contract.py``.

v2.1.1
======

Minor Changes
-------------

- bootstrap_controller - NFS CSI, iSCSI CSI, and pull-secret jobs stay standalone unless Preflight sets the matching include-in-workflow flag. RHEL system roles can be selected individually, with optional membership in the RHEL workflow after STIG.
- bootstrap_generate_env_vars - The Machine credential accepts an optional sudo password (``become_password``). A blank password is left out of the Controller credential and ``vault_machine_cred.yml``.
- bootstrap_generate_playbook_repo - Selected RHEL system roles copy an outside-Controller README next to the role playbooks.
- keycloak_login_events_exporter - Default image is ``registry.redhat.io/ubi9/python-312:latest`` so the exporter no longer runs on UBI Python 3.11.

Breaking Changes / Porting Guide
--------------------------------

- galaxy.yml - Publish the collection as ``infra.automation_development_office`` instead of ``infra.ado``. Install with ``ansible-galaxy collection install infra.automation_development_office`` (or the matching Automation Hub path). Existing ``infra.ado`` installs are a different collection name and are not upgraded in place. bootstrap_controller includes sibling roles as ``infra.automation_development_office.bootstrap_generate_env_vars`` and ``infra.automation_development_office.bootstrap_generate_playbook_repo``.

Bugfixes
--------

- bootstrap_controller - Project inventory sync no longer fails with "no vault secrets found" when group_vars are encrypted. Controller 4.7 rejects a Vault credential on an SCM inventory source, so bootstrap sets ANSIBLE_VARS_ENABLED on that source only. Job templates still use the organization vault credential. Direct inventories are unchanged.
- bootstrap_controller - Raise the Controller API read timeout from the ``ansible.controller`` default of 10 seconds to 120. Inventory creation looks up the organization by name and was failing with a read timeout on a slow Controller API. Set ``bootstrap_controller_request_timeout`` or ``aap_request_timeout`` to override it.
- bootstrap_controller - Retry each Controller credential create when the gateway returns HTTP 504. One timed-out Galaxy credential no longer fails bootstrap while another credential in the same batch succeeds. Existing credentials stay unchanged (``state=present``). Ansible 2.15 rejects ``delay`` on ``include_role``, so each credential is retried with a pause between attempts.
- bootstrap_controller - Retry each Controller host and group create when the gateway returns HTTP 504. One timed-out host, such as ``localhost``, no longer fails bootstrap while another host in the same batch succeeds. Existing hosts and groups stay in place (``state=present``). Ansible 2.15 rejects ``delay`` on ``include_role``, so each object is retried with a pause between attempts.
- bootstrap_controller - Retry each Controller inventory create when the gateway returns HTTP 504. One timed-out inventory no longer fails the bootstrap while the next inventory in the same task succeeds. Existing inventories stay unchanged (``state=present``).
- bootstrap_controller - Retry each Controller project create when the gateway returns HTTP 504 on ``/api/controller/v2/projects/``. One timed-out project no longer fails bootstrap. Existing projects stay in place (``state=present``). Ansible 2.15 rejects ``delay`` on ``include_role``, so each project is retried with a pause between attempts.
- bootstrap_controller - Retry the Controller organization lookup when the gateway returns HTTP 504. A timed-out lookup no longer stops bootstrap as if the organization were missing, and an existing organization is still not PATCHed.
- bootstrap_controller - Wait for a Controller job template create to finish before treating it as failed. The role was polling for 50 seconds while the API call is allowed 120 seconds, so a slow create such as ``ADO | RHEL Patch Host`` ended as ``Unknown Error``. Each template is also retried on its own. Existing templates stay in place (``state=present``).
- bootstrap_generate_env_vars - Resolve the Controller Source Control username from preflight ``git.username`` when it is set. A blank username stays ``oauth2`` for GitLab and GitHub, and ``x-token-auth`` for Bitbucket.
- bootstrap_generate_env_vars - Set ``postgresql_admin_password`` and related managed-DB inventory vars for standalone containerized AAP installs.
- bootstrap_generate_env_vars - Set ``redis_mode=standalone`` for single-node containerized AAP installs (default cluster mode requires six redis hosts).
- bootstrap_generate_env_vars - Set inventory ``bundle_dir`` when containerized ``bundle_install=true`` so the AAP containerized installer preflight does not fail.
- bootstrap_generate_playbook_repo - CLI bootstrap with only ``preflight_json`` uses that resolved username, the vault git token, and the generated auth mode. Extra vars and role parameters still win. The git remote URL stays free of the token. Bitbucket Bearer auth is stored in a mode 0600 include file.
- grafana_upload_alerts - Raised OpenShift CrashLoopBackOff alert to ``>8`` for ``15m`` and excluded abandoned lab namespaces ``aap24`` / ``selfserviceportal`` from the count so dead AAP 2.4 / portal leftovers stop paging.
- grafana_upload_alerts - Raised memory alert to node ``>92%`` / pod ``>95%`` of limit, require at least two offenders, and ``for: 20m`` to stop single tight-limit pods (e.g. OpenSearch) flapping the threshold.
- install_aap - After ``aap_setup_prepare``, force AAP 2.7 growth inventory groups, ``redis_mode=standalone``, ``ansible_connection=local``, non-root ``ansible_user`` (default ``cloud-user``), and metrics DB vars; run containerized setup as that user so installer preflight does not reject root.
- install_aap - Containerized preflight ``ansible_user_uid != 0``: run installer as non-root via ``sudo -u``, SSH to ``127.0.0.1`` as the install user, and do **not** set inventory ``ansible_become`` (it overrides play ``become: false`` so ``setup`` reports uid 0 on current ansible-core).
- install_aap / bootstrap_generate_env_vars - Set ``aap_setup_inst_force`` for standalone RHEL installs so ``aap_setup_install`` does not crash when pre-install URI checks return no HTTP status.
- ocp_aap_hub_harden - Stop ``aap-hub-stability`` CronJob from patching ``AnsibleAutomationPlatform`` / ``AutomationHub`` every run. Dual CR patches made the operators fight and flip Hub api/content ReplicaSets, which slowed galaxy sync and gateway UI. CronJob is vacuum/LWLock-only and defaults to hourly (``5 * * * *``). Also stop the role from patching ``gunicorn_timeout`` / nginx timeouts that fight platform defaults (100 vs 180) and thrash Deployments.
- ocp_devspaces - Fill blank custom getting-started sample ``url`` with the cluster built-in Empty Workspace UDI ``empty.yaml`` so the ADO sample card appears instead of falling back to stock tiles.
- ocp_devspaces - Fill blank custom sample URLs without Jinja ``namespace()`` so a string variable named ``namespace`` does not fail the task.
- ocp_devspaces - Publish ``getting-started-samples`` in the CheCluster namespace (dashboard), not the per-user app namespace.
- ocp_wait_operator - Avoid Jinja ``namespace()`` in CSV wait/summary (collides with string ``namespace`` var and raises ``AnsibleUnicode object is not callable`` during OpenShift Virtualization and other operator installs).
- ocp_zabbix - DB init Job looks for schema at ``/usr/share/doc/zabbix-server-postgresql/create.sql.gz`` (Zabbix 7 ubuntu images). Older ``zabbix-server-pgsql`` path remains as fallback.
- ocp_zabbix - Match GitLab/Grafana RHEL PostgreSQL on NFS: bump ``ado.infra/postgres-init-revision``, fail loud when userdata cannot be cleared before ``initdb``, and add ``zabbix_postgres_reset_data`` to wipe Deployment+PVC after a CrashLoop. Do not let empty preflight ``storage`` clobber a real StorageClass in generated group_vars.
- rhel_patching - The generated RHEL patch job template enables privilege escalation, and the patch play sets ``become``. Patching no longer requires that checkbox to be turned on by hand in Controller.

v2.1.0
======

Minor Changes
-------------

- ado-preflight-ui - OpenShift GitLab form shows Root password field (default ``redhat123``) like Grafana/Quay admin password.
- bootstrap - Wire EC2 instance create/delete/modify/info under the ``aws``
  component (``ec2_instance``). Seed playbooks import collection FQCNs
  ``infra.ado.aws.ec2.ado_ec2_instance_*``, share ``vault_aws.yml``, and
  generate Contoller job templates. Collection playbook files use
  underscores so FQCNs are addressable (dashes are invalid in collection
  playbook names).
- bootstrap - Wire S3 bucket policy set / set-from-file / info under the
  ``aws`` component (``s3_bucket_policy``). Seed playbooks import collection
  FQCNs ``infra.ado.aws.s3.ado_s3_bucket_policy_*``, share ``vault_aws.yml``,
  seed a Jinja sample policy (``policies/allow_list_and_read.json``), and
  generate Contoller job templates.
- bootstrap_controller - When the operator explicitly selects both MinIO and Quay, run Quay after MinIO so the bucket and API exist before Quay starts.
- bootstrap_controller - ``ADO | RHEL Patch Host`` now prompts for inventory, credential, and limit on launch (same as Register Host to Satellite).
- bootstrap_generate_env_vars - Added openshift_networking to preflight UI OpenShift apps and component vars template.
- bootstrap_generate_env_vars - Honor preflight ``component_options.quay`` ``minio`` by setting Quay object-storage vars and copying existing MinIO credentials. The option does not add the MinIO component.
- bootstrap_generate_env_vars - OpenShift apps domain and route hostnames still autofill from the base domain, but a typed override is kept via ``apps_domain_manual`` / ``hostname_manual`` instead of being overwritten.
- bootstrap_generate_env_vars - Optional ``additional_environments_create_group_vars`` copies the generated ``group_vars/all/<environment>`` tree into each other selected additional environment. Job template survey choices stay the same when the flag is off.
- bootstrap_generate_env_vars - Overlay GitLab and Zabbix ``database_provision`` / Postgres storage fields from preflight JSON.
- bootstrap_generate_env_vars - Quay MinIO object-storage vars inherit ``component_config.minio`` when the Quay S3 fields are empty.
- bootstrap_generate_env_vars - Treat ``component_apps.satellite`` as a first-class target-platform group so Satellite-only preflight JSON expands the same way as OpenShift, RHEL, and Patching.
- bootstrap_resolve_component - Added component defaults for openshift_networking, kubernetes_nmstate, and metallb.
- grafana - OpenShift Keycloak dashboard now includes a Successful logins by username table next to the existing Failed logins table.
- grafana_manage_folders - Default Grafana folders are Applications, Security, and Infrastucture. Each dashboards path defaults to ``dashboards/<folder name>`` and stays editable. Alert paths are no longer part of those folder rows. The shipped OpenShift dashboards upload into Infrastucture and the RHACS dashboard into Security when ``grafana_include_builtin_dashboards`` is true. Extra dashboard sources use one of those folder names. Alert upload starts from a separate ``Alerts`` folder at ``alerts/Alerts``. When Keycloak is selected and populated, the Grafana OIDC issuer URL is filled from the Keycloak hostname and realm. Pre-canned dashboards can be chosen one by one. The copied files are the lab dashboards under ``dashboards/<folder name>``. ``builtin_dashboards`` limits which of those files upload. Default OpenShift alert rules ship in ``alerts/Alerts`` for node readiness, node CPU, CrashLoopBackOff, a namespace whose Service has no endpoints, node or pod memory, and network drops or errors.
- grafana_upload_alerts - Keep a paused per-node rule for a kubelet that stops reporting, so it no longer disappears inside the NotReady count. The rule stays paused until it is turned on.
- grafana_upload_alerts - Upload each OpenShift alert rule to every selected Prometheus datasource and route ``ado=openshift-default`` alerts to an optional email contact point.
- grafana_upload_dashboards - Add pod and container filesystem and PVC usage to the Openshift Pod/Namespace Health dashboard. Container filesystem usage is red from 1 GiB. The PVC table lists every claim by requested size. Fill percent is red from 80 and is omitted when the kubelet reports the shared NFS export instead of the claim.
- grafana_upload_dashboards - Rename seeded OpenShift dashboard titles so the Grafana folder list describes what each board shows (health, capacity, API, certs, Keycloak) instead of leftover community names.
- grafana_upload_dashboards - Renamed the API server dashboard to Openshift API Server and removed the unused terraform and oncall annotation toggles.
- grafana_upload_dashboards - Renamed the cluster detail dashboard to Openshift Node Workloads.
- grafana_upload_dashboards - Renamed the etcd dashboard to Openshift etcd and replaced the empty cluster dropdown with a node selector.
- grafana_upload_dashboards - Renamed the node capacity dashboard to Openshift Node and Cluster Health, show Ready, NotReady, or Unknown for every node, add a cluster summary across the top, and add per-node storage and network charts. The node table uses readable headers, drops the extra label columns, highlights a node that is not Ready, and colors filesystem, memory, and CPU percent. A node name opens Openshift Node and Cluster Drilldown Health for that node. The storage and network section includes current bandwidth and packet drops for the selected node. Cluster operators, API, etcd, ingress, kubelet latency, and firing alerts are on this dashboard too. The pod memory table uses short column names and wider headers so Node, Namespace, Container, Pod, CPU, and memory fit. Memory request and limit show on each pod container, and the percent stays blank when there is no limit. The container-name rollup was the same numbers summed together, so it is removed. Container runtime latency uses the current CRI-O summary metric. Pod restart counts are the total since the container started, shown as a whole number. The namespace dropdown can be typed to search, and the pod table has one row per container. Upstream Update and GitHub links are removed, and translated panel titles use American English. The pod table drops the Namespace column, leads with Pod, and puts every metric for a container on one row. Column titles are Pod, Container, Node, CPU percent, CPU used, CPU request, CPU limit, Memory percent, Memory used, RSS percent, RSS, Memory request, Memory limit, Disk, and Restarts. Filter the Pod header to search. The Cluster dropdown lists datasource names from ``grafana_datasource`` and ``grafana_datasources`` instead of assuming Openshift-Prod and Openshift-Dev. Leave both empty to list every Prometheus datasource.
- grafana_upload_dashboards - Renamed the node pod dashboard to Openshift Pod/Namespace Health, added namespace and pod search, and linked each node pod count to the pods on that node. Namespace and pod search no longer blank the charts, and the cluster dropdown is gone. Namespace pod headlines now live on that same dashboard.
- grafana_upload_dashboards - Renamed the projects dashboard to Openshift Project Quota and made the namespace list searchable.
- infra.ado.gitlab_install - Provision Grafana-style dedicated RHEL PostgreSQL 15 for OpenShift GitLab (reuse ``gitlab-db-secret``, leave an existing alpine StatefulSet in place).
- infra.ado.ocp_aap_hub_harden - Can create dedicated Hub Postgres, migrate ``automationhub`` off shared Controller PG, then pin workers and the ``aap-hub-stability`` CronJob. Discovers AAP/Hub CR names when unset. Preflight AAP tools option ``dedicated_hub_postgres`` generates the playbook and Controller job template without selecting OpenShift.
- infra.ado.ocp_zabbix - Default new OpenShift Zabbix installs to dedicated PostgreSQL; keep MariaDB when that stack already exists or ``zabbix_database_type=mysql``.
- install_aap - Leave OpenShift AAP install unlicensed by default (``aap_ocp_install_license_mode: none``). Attach a manifest or RHN subscription later with ``aap_ocp_install_license_only`` or the AAP wizard.
- install_aap - Standalone RHEL install can override the bundle directory, use a local tarball, SSH to the VM with a user and password or private key, and pass ``gateway_tls_cert`` / ``gateway_tls_key`` paths into the installer inventory.
- install_aap / preflight - Install AAP can target OpenShift (operator + platform CR) or standalone RHEL (``aap_setup_*``). OpenShift still requires the AAP operator PackageManifest in the cluster catalog.
- keycloak_login_events_exporter - New role deploys a Prometheus exporter that polls the Keycloak/RHBK user-event store for ``LOGIN`` and ``LOGIN_ERROR`` and publishes gauges with username labels. Native ``keycloak_user_events_total`` does not include username. Bootstrap ships the playbook, Controller job template, and RHBK workflow node.
- molecule - Add ``integration_ec2_instance`` fakecloud scenario that runs
  create/info/modify/delete through the bootstrap promote +
  ``import_playbook`` path (same entry Contoller uses after seed generation).
- molecule - Add ``integration_s3_bucket_policy`` fakecloud scenario that
  runs set / set-from-file / info through the bootstrap promote +
  ``import_playbook`` path, plus ``integration_bootstrap_s3_bucket_policy``
  for preflight → generated content.
- ocp_acm - Before MultiClusterHub converge, detect leftover ACM hub state (stuck uninstall, stale validating webhooks), print a clear ADO prep message, and clean up so ACM hub resources and later OpenShift app installs are not poisoned. Optional ``ocp_acm_observability_reset_mco`` deletes prior MultiClusterObservability.
- ocp_devspaces - Added exporter-only playbook ``playbooks/devspaces/ado-devspaces-status-exporter.yml`` and ``status_exporter`` tag so a script refresh does not rerun the full Dev Spaces install.
- ocp_disconnected_install - Validate an exported disconnected OpenShift agent bundle, copy installer YAML into a per-run working directory, and write an atomic status file. Mirroring and boot media are later milestones.
- ocp_egress - New role for EgressIP and EgressFirewall management.
- ocp_metallb_install - New role for MetalLB Operator lifecycle with IPAddressPool, L2Advertisement, BGPPeer, and BGPAdvertisement support.
- ocp_network_policy - New role for NetworkPolicy, AdminNetworkPolicy, BaselineAdminNetworkPolicy, MultiNetworkPolicy, and EgressFirewall management.
- ocp_networking - New role for centralized OpenShift networking management with tenant networks, security policies, and dependency orchestration.
- ocp_nmstate_install - New role for Kubernetes NMState Operator lifecycle and NodeNetworkConfigurationPolicy management.
- ocp_quay - Add ``ocp_quay_storage_backend=minio`` so registry blobs use an already-installed MinIO (S3-compatible RadosGWStorage) instead of a local PVC. The role does not deploy MinIO.
- ocp_quay - When ``ocp_quay_storage_backend=minio``, load existing ``vars_minio.yml`` / ``vault_minio.yml`` and fill empty S3 host, keys, and namespace from those MinIO vars. Quay and MinIO stay separate installs.
- ocp_udn - New role for UserDefinedNetwork, ClusterUserDefinedNetwork, and NetworkAttachmentDefinition management.
- playbooks/aws/ec2 - Avoid play-level empty defaults that overrode host
  facts promoted before ``import_playbook``; add optional
  ``ec2_instance_filters`` on create for match/idempotency control
  (needed for fakecloud).
- playbooks/aws/s3 - Add portable S3 bucket policy collection playbooks with
  optional endpoint/path-style support for fakecloud and disconnected labs.

Bugfixes
--------

- bootstrap_controller - AAP 2.5+ apply now dispatches inventory groups via ``infra.aap_configuration.controller_host_groups`` (correct role name). Emitting ``rhel_servers`` after the Patch Host host-pattern fix incorrectly called a non-existent ``controller_groups`` role and failed bootstrap with ``ERROR! the role 'controller_groups' was not found``.
- bootstrap_controller - Additional Hub collection publish now skips when the version already exists in ``validated``, ``published``, ``rh-certified``, or pulp, and does not fail when the reserved ``redhat`` namespace or certified collections are already present.
- bootstrap_controller - Hub skip-if-exists GETs now retry on 502/503/504 instead of failing bootstrap when Automation Hub or its route is briefly unavailable (``no healthy upstream``).
- bootstrap_controller - License-only AAP attach no longer skips playbook and job-template generation. Only a full operator install omits ``ado-aap-ocp-install-bootstrap``.
- bootstrap_controller - Satellite content-view job template now uses the local bootstrap inventory instead of ``<org>-Satellite-Server-Inventory``. That server inventory is only created for Satellite install or OIDC, so RHEL / patching / Satellite client runs no longer fail looking for a missing Satellite inventory.
- bootstrap_controller - Skip the pre-apply git commit/push when ``git_mode`` is ``manual`` (auto-push unchecked). That task previously always pushed and failed non-interactive bootstrap runs that left generated content local on purpose.
- bootstrap_controller - Stop PATCHing existing Controller organizations on AAP 2.5+. Lookup first and create only when missing so bootstrap no longer fails with ``Unable to update organization 400`` / ``Failed to sync resource``.
- bootstrap_controller - Wire ``ADO | Deploy OpenShift Compliance Operator`` into the OpenShift workflow so AAP and the local no-AAP runner execute the same ``playbooks/ocp_compliance/ado-deploy-bootstrap.yml`` playbook.
- bootstrap_controller / bootstrap_generate_env_vars - Create Contoller inventory group ``rhel_servers`` for generated RHEL hosts so system-role, STIG, and compliance playbooks that still use that group pattern continue to work.
- bootstrap_controller / bootstrap_generate_env_vars - Create and attach Controller Galaxy credentials when Galaxy setup is enabled even if the shared Hub token is empty. Per-credential API tokens are used when set.
- bootstrap_generate_env_vars - Derive AAP, ECK/Kibana, Kafka, and GitOps route hostnames from ``openshift.apps_domain`` the same way as Grafana and Quay so the apps domain is typed once.
- bootstrap_generate_env_vars - Derive OpenShift app route hostnames (Grafana, RHBK, GitLab, Quay, Zabbix, and the other routed apps) from ``openshift.apps_domain`` so the domain is typed once.
- bootstrap_generate_env_vars - Derive ``openshift.apps_domain`` as ``apps.<domain>`` from the preflight base infrastructure domain unless ``apps_domain_manual`` is true.
- bootstrap_generate_env_vars - Keep ``ocp_compliance`` in the preflight OpenShift app catalog so selecting OpenShift Compliance Operator generates ``playbooks/ocp_compliance/ado-deploy-bootstrap.yml`` for both AAP job templates and the local no-AAP runner.
- bootstrap_generate_env_vars - Keep ``pause_for_push`` / ``pause_after_generate`` false in generated ``aap_config_vars`` so manual git mode never waits on an interactive pause.
- bootstrap_generate_env_vars - License-only attach keeps the AAP playbook/JT selector and does not force ``generate_env_vars_use_aap`` off the way a greenfield operator install does.
- bootstrap_generate_env_vars - Quay MinIO object storage reads host, port, namespace, bucket, access key, and secret key from the Quay preflight fields. It no longer expects the MinIO component form or an empty ``ocp_quay_s3_secret_key`` vault stub.
- bootstrap_generate_env_vars - Quay ``component_options.quay`` ``minio`` points at an existing MinIO and no longer auto-selects or deploys the MinIO component.
- bootstrap_generate_env_vars - Stop writing AAP OAuth and other vault secrets into Ansible task results (``no_log`` on vault templates).
- bootstrap_generate_env_vars - Store the OpenShift API token in ``vault_openshift.yml`` instead of ``infra_config_vars.yml``.
- bootstrap_generate_env_vars - Write Capsule install vars only when ``satellite_capsule_install`` is selected. Stop templating ``capsule_install_req_dirs`` against undefined ``capsule_install_pulp_size`` during Satellite-only bootstrap.
- bootstrap_generate_env_vars / ado-preflight-ui - Client Satellite Registration now collects Satellite API hostname, organization, username, and password when Satellite Server Install is not selected. When Server Install is selected, those values inherit from the server tab (admin password fills the API password when service-account credentials are empty). Empty service-account username no longer overwrites the ``admin`` fallback used by ``infra.ado.rhel_sat_reg``.
- bootstrap_generate_env_vars / gitlab_install - Wire OpenShift GitLab ``component_config.gitlab.root_password`` into ``vault_gitlab.yml`` / ``gitlab_install_root_password`` (was only collected for Standalone).
- bootstrap_generate_playbook_repo - Always copy ``configure-idm-acme-clusterissuer-tasks.yml`` with the cert-manager deploy playbook. Mode pruning still drops the dedicated IdM ACME job-template playbook, but the deploy include must not be left without its sibling file on Contoller.
- bootstrap_generate_playbook_repo - Include ``community.crypto`` in the preflight Hub collection list and Controller requirements. OpenSSH and certificate tasks need it on project sync.
- bootstrap_generate_playbook_repo - ``ADO | RHEL Patch Host`` now targets ``hosts: all`` so Contoller inventory selection works. Previously the playbook required a ``rhel_servers`` group that bootstrap never created, so changing the JT inventory still produced ``Could not match supplied host pattern, ignoring: rhel_servers``.
- bootstrap_resolve_component - Grafana registry now sets the same ``operator_namespace`` / ``operator_subscription_namespace`` keys other OpenShift apps already set, so resolve overwrites an ACS/GitOps leak instead of waiting in ``openshift-operators``.
- ci - Mock ``amazon.aws`` EC2 and S3 modules so production ansible-lint can resolve the AWS playbooks without installing collection dependencies.
- ci - Mock ``infra.ado.ocp_disconnected_install`` so offline ansible-lint can syntax-check the disconnected install bundle playbook.
- gitlab_install - Wipe the whole PostgreSQL PVC root when ``userdata`` has no ``PG_VERSION`` (recovers leftover files from the prior bad mountPath), chmod for NFS root_squash, surface pod status on Ready wait failure, and add ``gitlab_install_postgres_reset_data`` to delete Deployment+PVC.
- gitlab_install / grafana_install / ocp_zabbix - Mount RHEL PostgreSQL PVC at ``/var/lib/pgsql/data`` for both init and postgres containers. Mounting postgres at ``.../userdata`` while init created ``userdata/`` on the volume caused ``initdb: directory exists but is not empty`` CrashLoopBackOff. Init now clears non-``PG_VERSION`` leftovers so a broken empty volume can re-init.
- gitlab_install / ocp_zabbix - Bind ``anyuid`` to the dedicated Postgres ServiceAccount instead of the namespace ``default`` account.
- grafana_install - Raise the Grafana memory limit to 2Gi and allow ``/api/health`` 10 seconds to answer, so a busy Grafana stays Ready.
- grafana_install - Set Grafana ``plugins.preinstall_auto_update`` to ``false`` so Grafana 13.2.3 does not rewrite bundled datasource plugins on the read-only image directory. Remove a leftover ``copy-bundled-plugins`` init container instead of copying those plugins onto the PVC.
- grafana_install / gitlab_install / ocp_zabbix - Use Quay-proven RHEL PostgreSQL pattern on NFS: mount PVC at ``/var/lib/pgsql/data/userdata`` for init and postgres, strip entrypoint ``chmod``/``chown`` (NFS root_squash), and wipe non-``PG_VERSION`` leftovers before initdb. Add ``grafana_install_postgres_reset_data`` like GitLab.
- grafana_upload_dashboards - Bind ``datasource: null`` panels to the folder Prometheus target (or ``${datasource}``) so Alert Analysis and other community boards honor the K8S dropdown instead of staying on the default cluster.
- grafana_upload_dashboards - Removed the cert-manager expiry notes and the hardcoded application-name list. The dashboard now lists each cert-manager certificate once, with issuer and Ready status. The dashboard also shows cert-manager, ClusterIssuer, and ACME request status so a Ready issuer is separate from a failed order.
- infra.ado.bootstrap_controller - Hub-only / Hub EE uses the form organization, looks it up first, and creates it only when missing. An existing org no longer fails the run, and stale extra orgs from leftover Controller YAML are not created.
- install_aap - Do not force a database wipe on every OpenShift AAP install. Default ``aap_ocp_install_reset_database`` is false. When a reset is requested, treat a missing AnsibleAutomationPlatform CR or 403/Forbidden as skip so greenfield installs do not fail.
- install_aap - RHEL install play targets the VM in ``aap_setup_ssh_host`` instead of falling back to inventory host ``bastion`` or the AAP route ``hostname``, which skipped the install with no matching hosts.
- install_aap - When license is deferred, do not fail the OpenShift install because ``infra.aap_utilities.aap_ocp_install`` is still waiting for controller/hub/eda routes after the platform/gateway route is up.
- keycloak_login_events_exporter - Skip the role with a task ``when`` instead of ``meta: end_role``, which ansible-core 2.17 rejects.
- ocp_aap_hub_harden - ``pg_restore`` must succeed before Hub is pointed at dedicated Postgres. The dedicated-database secret and maintenance CronJob are applied only when separation is enabled or Hub is already on that secret.
- ocp_devspaces - Status exporter now probes the CheCode editor container and common extension directories. The old ``tooling-container`` + ``/checode/remote/extensions``-only scrape left Grafana plugin / CheCode extension tables empty on Running workspaces.
- ocp_metallb_install - Prefix the MetalLB status register with the role name so ansible-lint ``var-naming[no-role-prefix]`` passes.
- ocp_networking - Load ``vault_openshift.yml`` in the networking bootstrap playbook so the OpenShift API token is available after it moved out of ``infra_config_vars.yml``.
- ocp_networking - Prefix internal task variables with the role name so ansible-lint ``var-naming[no-role-prefix]`` passes.
- ocp_networking - Put Jinja only at the end of task names so production ansible-lint ``name[template]`` passes for the networking roles.
- ocp_nmstate_install - Prefix NNCP state variables with the role name so ansible-lint ``var-naming[no-role-prefix]`` passes.
- ocp_operator_subscription - Treat empty ``operator_subscription_name`` as unset and use ``operator_name-sub``, the same empty-string rule this role already uses for subscription namespace.
- ocp_quay - Assert message for missing S3 vars points at the Quay tab, not at deploying MinIO.
- ocp_quay - Create the Quay Database admin with ``POST /api/v1/user/initialize`` using the Quay tab password (``vault_ocp_quay_admin_password``). ``USER_INITIALIZE`` in ``config.yaml`` is not a Quay setting and never set the login password. Reruns reset an existing admin password to the vault value. Vault no longer hardcodes username ``admin``.
- ocp_quay - Create the Quay MinIO bucket with ``registry.redhat.io/ubi9/python-311`` instead of ``quay.io/minio/mc:latest``, which disconnected clusters cannot pull. Credentials stay in a Secret so a failed wait no longer dumps the Job spec (and MinIO password) into playbook output.
- ocp_quay - Hash the existing admin password with libcrypt and store it in ``password_hash``. Empty MinIO host, port, namespace, and access-key placeholders inherit ``vars_minio.yml``.
- ocp_quay - Pull Quay and Redis from ``registry.redhat.io`` instead of ``quay.io/projectquay/quay`` and ``docker.io/redis``. Installing Quay no longer requires access to Quay or Docker Hub.
- ocp_rhbk_client_secrets - Surface Keycloak admin token HTTP status and error fields when password grant fails instead of a fully censored ``no_log`` fatal, so operators can distinguish 503 (RHBK down) from 401 (bad admin password).
- ocp_virtualization - Build the bridge NetworkAttachmentDefinition name from the VM namespace. The previous default always wrote ``ado-built-vm/br-ex-network``.
- ocp_virtualization - Create the VirtualMachine with ``kubernetes.core.k8s`` when it is missing. The validated ``infra.openshift_virtualization_ops`` collection has no ``vm_provision`` role, so the previous include failed every Controller job.
- ocp_wait_operator - Match Succeeded CSVs with a safe name/phase check instead of ``selectattr('status.phase')`` (that raises when status is missing and, with ``no_log: true``, only showed "output hidden"). Failure now prints CSV phases and Subscription state/currentCSV.
- ocp_wait_pods - Treat ``Succeeded`` Job pods as healthy and fail with a compact name/phase list instead of dumping full Pod objects.

Documentation Changes
---------------------

- Added ``ocp_egress``, ``ocp_metallb_install``, ``ocp_network_policy``, ``ocp_networking``, ``ocp_nmstate_install``, and ``ocp_udn`` to the collection README role index, where they were missing.
- README - Document AWS collection playbooks (EC2 instance and S3 bucket
  policy), shared ``vault_aws.yml`` bootstrap apps, and fakecloud Molecule
  coverage pointers.
- Replaced the ``molecule test -s <role>`` instructions in the six networking role READMEs, which referenced scenarios that do not exist, with a note that coverage is still outstanding and requires a live OVN-Kubernetes cluster.
- ocp_egress - Documented the egress-assignable node label required by EgressIP, first-match rule ordering for EgressFirewall, and the ``tenant`` namespace label the default ``namespaceSelector`` relies on.
- ocp_metallb_install - Documented that ``ocp_metallb_config.enabled`` gates the caller rather than the role itself, that an IPAddressPool without a matching advertisement is unroutable, and the address-range prerequisites.
- ocp_network_policy - Documented the supported kinds and their resolved API versions, the ``namespace``-based routing between the namespaced and cluster-scoped code paths, and the ``force: true`` replace semantics.
- ocp_networking - Documented the five-phase execution order, the nested PreFlight tenant schema, the valid ``network_policy`` and ``multi_network_policy`` template values, the ``egress_firewall`` rule shape, and the cluster security schema. Corrected the documented ``ocp_networking_ocp_version`` default (``4.17`` to ``4.18``), replaced the invalid ``template: default-deny`` usage example, and listed the ``create_tenant_namespaces.yml`` and ``build_custom_np.yml`` task files that were missing from the role structure.
- ocp_nmstate_install - Documented the generated bridge and bond desired state, the interface-naming requirement across selected nodes, and the ``nodenetworkstate``/``nncp``/``nnce`` verification commands.
- ocp_udn - Added a resource_type/topology support matrix, documented that Layer2 and Localnet flatten ``subnets`` to CIDR strings while Layer3 is passed through verbatim, and explained the ``ipam.lifecycle`` default and its role in virtual machine live migration.

v2.0.0
======

Minor Changes
-------------

- ado-preflight-ui - Admin HTPasswd form includes Login button name (IdP) wired through bootstrap vars and Contoller JT survey.
- ado-preflight-ui - Move Credentials and Git under AAP Configuration tabs; RHBK OpenShift form adds TLS mode (edge / cert-manager / own cert upload).
- bootstrap_controller - Add ``ADO | Satellite Capsule Install`` job template wired to ``infra.ado.capsule_install``.
- bootstrap_controller - Include selected Pega playbooks and job templates in generated bootstrap output.
- bootstrap_controller - Nest cert-manager under ``ADO | Cert Manager Workflow`` (deploy, optional IdM ACME / AWS PCA, optional default ingress), referenced from ``ADO | OpenShift Workflow`` like RHBK and Grafana.
- bootstrap_generate_env_vars - Map Pega disconnected inputs and remove obsolete lab-specific generated defaults.
- bootstrap_generate_env_vars - Map delivery and policy inputs.
- bootstrap_generate_env_vars - Write ``capsule_install_*`` variables into ``vars_satellite.yml`` / ``vault_satellite.yml`` and seed a dedicated Capsule AAP inventory.
- bootstrap_generate_playbook_repo - Generate GitOps and policy files.
- bootstrap_generate_playbook_repo - Generate ``playbooks/satellite/ado-install-capsule-bootstrap.yml`` for the ``satellite_capsule_install`` app.
- bootstrap_generate_playbook_repo - Generate a local component execution plan and CLI runner from selected playbooks and existing workflow ordering. Validate selections and required survey inputs, preview commands, and stop execution on the first failed playbook without requiring Controller.
- bootstrap_generate_playbook_repo - Local no-AAP component runner accepts per-playbook ``step_options`` (typed ``vars``, optional ``state``, and freeform ``extra_args``) so Preview/Run can override Common extra vars for a single step.
- bootstrap_generate_playbook_repo - Local no-AAP component runner no longer re-prompts Contoller survey fields; generated ``group_vars`` from the form are the source of truth.
- bootstrap_generate_playbook_repo - Replace the Pega failure placeholder with the ocp_pega role.
- bootstrap_resolve_component - Prefer RHBK operator channel ``stable-v26.2`` so login-event metrics are available after upgrade.
- capsule_install - Added HAProxy template and integration_capsule_install Molecule scenario.
- capsule_install - Added firewall, DNS, and custom Capsule certificate generation tasks after package installation.
- capsule_install - Added package installation after storage configuration when ``satellite-capsule`` is not already installed.
- capsule_install - Ensure ``firewalld`` is installed before enabling the ``RH-Satellite-6-capsule`` service and opening load-balancer ports.
- capsule_install - Install packages from ``capsule_install_packages`` instead of ``satellite_install_packages``.
- capsule_install - Renamed OAuth consumer facts to ``capsule_install_foreman_proxy_oauth_consumer_key`` and ``capsule_install_foreman_proxy_oauth_consumer_secret``.
- capsule_install - Renamed numbered task files to install_capsule, post_config, sync_capsule, and haproxy; wired full install flow in main.yml.
- capsule_install - Skip load-balancer firewall delegation when ``capsule_install_loadbalancer_fqdn`` is unset so non-HAProxy runs do not fail firewall configuration.
- cert_manager - Preflight issuer selection uses clearable options (IdM ACME, AWS PCA, Custom); unchecking all keeps operator-only deploy (``mode=cert``). Contoller workflow follows cert-manager plus optional issuer and/or Default Ingress Cert.
- ci - Add the Red Hat partner certification checker workflow and Dependabot updates for GitHub Actions.
- galaxy.yml - Add the ``infrastructure`` tag required by Automation Hub import checks.
- grafana - Added standalone content playbooks under ``playbooks/grafana/`` (datasources, folders, dashboards, alerts, combined) for manual Contoller JT wiring without bootstrap install.
- grafana - Keycloak metrics dashboard adds login success/fail panels and failed-login table/rate by Keycloak ``error`` (bad password / unknown user).
- grafana_install - Add optional PostgreSQL backend for new OpenShift Grafana installs (``grafana_database_type: sqlite|postgres``). When postgres and ``grafana_database_provision=true`` (default), create Secret/PVC/Deployment/Service ``grafana-postgres`` and configure the Grafana CR ``database`` section. External Postgres is supported with ``grafana_database_provision=false`` plus host/user/ password. SQLite remains the default; SQLite→Postgres data migration is not automatic (separate follow-up workflow).
- grafana_install - Gate operator/CR install on ``grafana_install_scope=install`` so OIDC/email configure JTs no longer re-apply the full install path.
- grafana_upload_dashboards - Allow ``recurse: false`` on folder sources.
- install_rhbk - Add ``event_metrics_user_enabled`` / ``install_rhbk_event_metrics_user_enabled`` (default false until RHBK 26.2+) plus ServiceMonitor for management ``/metrics``.
- ocp_absent_cleanup - New role: safe OpenShift absent cleanup gate for Terminating namespaces, stuck finalizers, leftover CSVs/InstallPlans, and Deployments/pods (explicit namespace allowlist; refuses kube-* / platform NS).
- ocp_acm - Optional Multicluster Observability (``ocp_acm_observability_enabled``) creates the observability namespace, ``thanos-object-storage`` secret, and ``MultiClusterObservability`` CR so Fleet Virtualization Overview can show metrics. Requires S3-compatible object storage (MinIO supported). Preflight ACM tab checkbox + S3 fields.
- ocp_acm_policy - Generate namespace-label policies with explicit placement.
- ocp_devspaces - Default ``ocp_devspaces_status_exporter_enabled`` / preflight ``status_exporter_enabled`` to ``true`` so Grafana Dev Spaces dashboards get phase and VS Code extension metrics out of the box.
- ocp_devspaces - Optional DevWorkspace status metrics exporter (``status_exporter_enabled``) for Grafana; portable ``dw_*`` labels in the Dev Spaces operator namespace.
- ocp_devspaces - Share CheCluster rendering for direct and GitOps generation.
- ocp_devspaces - Status exporter can scrape VS Code extensions from Running workspace pods (``devworkspace_vscode_extension`` metric; needs pods/exec RBAC).
- ocp_devspaces / preflight - Add custom getting-started sample fields (display name, git/devfile URL, bundled ADO icon or upload) so Dev Spaces can replace stock samples with an ADO-branded card.
- ocp_gitops_application - Generate Applications and resource bundles.
- ocp_htpasswd_admin / bootstrap_generate_env_vars - Preflight ``openshift.htpasswd_idp_name`` sets the OpenShift console login button (OAuth IdP name); secret defaults to ``<idp>-secret``.
- ocp_image_registry - Add optional OpenShift integrated image registry enablement with merge-only Config patch, operational PASS/FAIL reporting, Contoller JT/workflow wiring, bootstrap prep, and preflight option ``integrated_image_registry``.
- ocp_mtv - New role plus bootstrap playbook / Contoller JT / OpenShift workflow node for Migration Toolkit for Virtualization (``mtv-operator`` + ``ForkliftController``). Preflight OpenShift app ``mtv``.
- ocp_namespace - ``state=absent`` now runs ``ocp_absent_cleanup`` before and after delete so every OpenShift namespace uninstall gets the same stuck-cleanup behavior.
- ocp_nfs_storage - Bundle ``csi-driver-nfs`` Helm chart ``files/charts/csi-driver-nfs-4.11.0.tgz`` (~12 KiB) and install from that path by default so bootstrap / Contoller runs do not need GitHub ``helm repo add``. Set ``ocp_nfs_storage_use_bundled_chart=false`` to use the upstream charts URL, or ``ocp_nfs_storage_chart_path`` for a custom archive. Container images referenced by the chart are unchanged.
- ocp_operator_subscription - ``state=absent`` runs ``ocp_absent_cleanup`` with CSV name match (workloads off by default for shared namespaces).
- ocp_pega - Add local-chart Helm deployment with offline image validation and optional OpenSearch and Backing Services.
- ocp_virtualization_install - Honor ``ocp_virtualization_install_enable_kube_secondary_dns`` by setting HyperConverged ``featureGates.deployKubeSecondaryDNS`` when creating the CR.
- preflight - RHBK checkbox for user-event metrics (enable after upgrading off ``stable-v26.0``).

Bugfixes
--------

- acm playbook - Stop passing a self-referential ``operatorgroup: "{{ operatorgroup | default(...) }}"`` into ``ocp_operatorgroups``. That recursion aborts absent after hub cleanup already succeeded; use the value from ``bootstrap_resolve_component``.
- acm playbook - Uninstall MultiClusterHub/subscription before OperatorGroup and namespace so hub controllers cannot recreate the OG mid-absent run.
- ado-preflight-ui - Typing Additional ansible-playbook options no longer swaps the playbook preview pane back to the bootstrap scaffolding command; click Preview commands to refresh.
- bookstack_openshift - OIDC-only scope reads existing bookstack-app Secret for APP_KEY before redeploy (fixes undefined bookstack_openshift_app_key_effective).
- bookstack_openshift - Remove invalid ``validate_certs`` from ``kubernetes.core.k8s*`` OIDC tasks (conflicting action statements).
- bootstrap_controller - Add missing ``Alt Routes Workflow`` nested node so OpenShift workflow success edges to alternate routes resolve when that sub-workflow is generated.
- bootstrap_controller - Hub Pulp URI auth no longer sets ``headers`` to ``omit`` under basic-auth (empty OAuth/Hub token), which left ``bootstrap_controller_hub_uri_headers`` undefined and crashed collection publish on hub-only / standalone runs.
- bootstrap_controller - Hub publish finds prebuilt ``infra-ado-*.tar.gz`` under ``/opt/ado-collections`` as well as ``/workspace``, so force updates stage the exact preflight tarball instead of silently rebuilding from ``ado-source``.
- bootstrap_controller - Hub-only collection/EE publish no longer skipped after a prior license-attach left ``aap_ocp_install_license_only`` / ``aap_install_during_bootstrap`` in group_vars. Resolve install flags from preflight only; only a full AAP operator install blocks Contoller apply (license-only attach does not).
- bootstrap_controller - Keep Configure LDAP in OpenShift on the OpenShift workflow when ldap_auth is selected (JT alone is not enough).
- bootstrap_controller - Lengthen Hub pulp import/promote waits (default ~10m; ~20m for tarballs >= 30MB such as ``redhat.rhel_system_roles``) so large collection publishes finish before Hub EE push.
- bootstrap_controller - Move ``environment`` off ``include_role`` onto a surrounding ``block`` in ``install_nfs_csi.yml``, ``install_iscsi_csi.yml``, and ``install_htpasswd.yml`` so ansible-core that rejects ``environment`` on IncludeRole no longer fails bootstrap CSI/HTPasswd prep.
- bootstrap_controller - Pass ``KUBECONFIG`` / ``K8S_AUTH_KUBECONFIG`` into ``ocp_image_registry`` during bootstrap prep, matching HTPasswd and CSI install tasks.
- bootstrap_controller - Resolve NFS/iSCSI CSI inputs with ``set_fact`` before ``include_role`` instead of ``ocp_* | default(alias)`` on the same var name, which recursed under ansible-core and failed the NFS CSI assert during bootstrap.
- bootstrap_controller - Retry Hub EE ``skopeo copy`` on registry 502/gateway flakes (skopeo ``--retry-times``/``--retry-delay`` plus Ansible retries).
- bootstrap_controller - Skip IdM ACME and AWSPCA job templates unless ``bootstrap_controller_cert_manager_mode`` is ``idm_acme`` or ``aws_pca``.
- bootstrap_controller - Treat OpenShift option ``nfs_csi`` / ``iscsi_csi`` as enabling install during bootstrap by default (``install_*_during_bootstrap`` defaults to true when the option is selected), so selecting the option in preflight actually runs the CSI install tasks.
- bootstrap_controller - Treat cert-manager ``mode=custom`` like ``cert`` when pruning OpenShift workflow nodes so IdM ACME and AWS PCA job templates are omitted unless those modes are selected.
- bootstrap_controller - Wait for an existing project update and reuse it when its source matches, instead of queuing a duplicate sync. Preserve failures rather than accepting stale successful revisions, and display actual project-update output in failure guidance.
- bootstrap_controller - Wire ``ADO | Deploy OpenShift Virtualization`` into the OpenShift workflow so selecting ``ocp_virtualization`` keeps a parallel root node (it was pruned because the JT existed but was never in ``simplified_workflow_nodes``).
- bootstrap_generate_env_vars - Admin HTPasswd rejects empty passwords instead of writing blank hashes (no silent ``redhat123`` default).
- bootstrap_generate_env_vars - Admin HTPasswd vault templates no longer hardcode ``redhat123``. Write real ``htpasswd_users`` into ``vault_htpass_admin.yml``, ``vault_admin_htpasswd.yml``, and ``vault_openshift.yml`` from preflight; drop the bogus ``admin_htpasswd: redhat123`` stub key.
- bootstrap_generate_env_vars - Always derive RHACS Central hostname as ``central.<apps_domain>`` when apps domain is set; ignore stale preflight form overrides for ``component_config.acs.hostname``.
- bootstrap_generate_env_vars - Clear stale ``license_only`` / ``install_during_bootstrap`` when preflight has attach/install off.
- bootstrap_generate_env_vars - Console Banner delete clears leftover banner text/color keys from prior adds in ``vars_openshift.yml``.
- bootstrap_generate_env_vars - Do not drop an explicit preflight StorageClass on ocp-dev (including synology-nfs-csi). Emptying storage left ACS/Quay/MinIO with no storage in group_vars.
- bootstrap_generate_env_vars - Exclude disabled Galaxy credentials from generated organization attachments so disabling public Galaxy is respected by bootstrap.
- bootstrap_generate_env_vars - For OpenShift RHBK, Grafana, and GitLab (standalone option not selected), do not write any ``standalone_*`` fields or RHEL ``install_*`` / zip / RPM / edition vars into group_vars — only when Standalone is selected.
- bootstrap_generate_env_vars - Hub hostname auto-discovers from Contoller ``aap.hostname`` unless ``hub_hostname_manual`` is true, so stale imported ``hub_hostname`` values no longer publish collections to the wrong Hub.
- bootstrap_generate_env_vars - Ignore stale ``component_apps.openshift`` entries that are not in the preflight UI checkbox catalog so leftover imports no longer generate unrelated playbooks.
- bootstrap_generate_env_vars - Ignore stale top-level ``components[]`` leftovers for non-UI OpenShift playbook apps (for example ``gitlab_runner``) so console-banner-only bootstrap no longer generates Deploy GitLab Runner in the local no-AAP run plan.
- bootstrap_generate_env_vars - Ignore stale top-level ``components[]`` leftovers for non-UI OpenShift playbook apps (for example ``gitlab_runner``) so option-only selections do not generate those playbooks.
- bootstrap_generate_env_vars - OpenShift Admin HTPasswd playbooks are generated only when ``component_options.openshift`` includes ``admin_htpasswd`` (not merely because admin username/password fields are present).
- bootstrap_generate_env_vars - Pass Quay OIDC client/realm and optional client secret from preflight ``component_config.quay``.
- bootstrap_generate_env_vars - Pin ``operator_channel: stable`` (and related subscription vars) into ``vars_ocp_virtualization.yml``; reject ACM-style ``release-*`` channels for CNV/HCO.
- bootstrap_generate_env_vars - RHBK OpenShift TLS supports ``manual`` mode (``tls.crt`` / ``tls.key`` into vault) alongside edge and cert-manager; stop silently defaulting Keycloak admin password to ``redhat123`` when unset.
- bootstrap_generate_env_vars - Select the console banner playbook only when ``console_banner`` is in OpenShift options (not merely because ``openshift.banner_text`` is present in imported preflight JSON).
- bootstrap_generate_env_vars - Stop forcing ``install_rhbk_platform: rhel`` when preflight UI ships default ``standalone_hostname`` / zip fields without the ``standalone`` RHBK option selected. OpenShift Deploy RHBK stays on the operator path; standalone ZIP vars apply only when ``standalone`` is checked.
- bootstrap_generate_env_vars - Stop wiping synology-nfs-csi storage on ocp-dev when that is also the cluster default (Quay/ACS/MinIO lost storage and ACS tried to patch PVCs to empty storageClassName).
- bootstrap_generate_env_vars - Wire OpenShift console banner ``state`` (add/update/delete), LDAP Auth ``ldap_config`` IdM fields, and OAuth/RHBK client/realm/scopes from preflight ``openshift.*`` into generated vars/vault.
- bootstrap_generate_env_vars - Write Admin HTPasswd ``htpasswd_users`` / ``htpasswd_pass`` into both ``vault_htpass_admin.yml`` (Contoller JT component) and ``vault_admin_htpasswd.yml`` (env-gen stub name). Fail hard when Admin HTPasswd is selected with an empty password — no silent default.
- bootstrap_generate_playbook_repo - Cert-manager Deploy creates ClusterIssuer ``idm-acme`` when ``ocp_cert_manager_mode`` / ``mode`` is ``idm_acme`` (preflight IdM ACME tab). Selecting that mode and running Deploy alone previously installed only the operator; the issuer stayed on a separate playbook/JT. Contoller Deploy JT uses the same playbook; the OpenShift workflow still runs ``ADO | Configure IDM ACME ClusterIssuer`` after Deploy when mode is ``idm_acme``.
- bootstrap_generate_playbook_repo - Cert-manager Deploy honors ``state=absent``: removes ADO ClusterIssuers (``idm-acme``, ``root-ca-issuer``, and optional extras), unsubscribes CSVs, deletes OperatorGroup and namespaces, and skips wait/configure steps that previously re-verified a still-running operator. Other ClusterIssuers on the cluster are left in place.
- bootstrap_generate_playbook_repo - Cert-manager ``state=absent`` now assert-gates operand/operator namespaces to the allowlist, then sweeps leftover CSVs/InstallPlans/Deployments/pods, re-deletes webhooks, clears cert-manager APIServices, and fails if namespaces remain. Prior runs deleted Subscriptions but left Failed CSVs that recreated Deployments and stuck ``cert-manager`` namespaces Terminating for hours.
- bootstrap_generate_playbook_repo - Cert-manager ``state=absent`` now uninstalls in a fixed order: ClusterIssuers and namespaced CRs (strip finalizers), admission webhooks, OLM Subscription/CSV, OperatorGroup, then namespaces with quick force-finalize. Prior deletes left webhooks and Terminating namespaces that broke every reinstall.
- bootstrap_generate_playbook_repo - Cert-manager absent CR flatten no longer uses ``json_query`` (requires jmespath). Loop-append resources so uninstall works in the preflight pod EE.
- bootstrap_generate_playbook_repo - Cert-manager absent removes ``cert-manager-webhook`` Validating/MutatingWebhookConfigurations before deleting namespaces so uninstall does not leave orphans that block the next install.
- bootstrap_generate_playbook_repo - Cert-manager absent uses ``ocp_absent_cleanup`` for namespace sweeps instead of one-off tasks.
- bootstrap_generate_playbook_repo - Create Admin HTPasswd playbook loads dedicated htpasswd vaults last so Contoller uses the preflight password.
- bootstrap_generate_playbook_repo - Default Ingress Cert no longer generates IdM ACME and AWSPCA local playbooks; those follow cert-manager mode, matching Contoller workflow gates.
- bootstrap_generate_playbook_repo - Deploy RHBK / Grafana / GitLab playbooks prefer the OpenShift route host over a poisoned standalone hostname.
- bootstrap_generate_playbook_repo - Gate RHBK Deploy present vs absent like ACM (wait operator / Keycloak CR / realm only on present; absent tears down CR → Subscription → OG → namespace without waiting for CSV).
- bootstrap_generate_playbook_repo - Generated ``ansible.cfg`` uses ``stdout_callback = default`` so bootstrap does not fail on removed ``community.general.yaml`` (community.general 12+).
- bootstrap_generate_playbook_repo - Keep ``configure-idm-acme-clusterissuer-tasks.yml`` gated with the IdM ACME playbook so Contoller JT ``playbooks/cert-manager/ado-configure-idm-acme-clusterissuer.yml`` is not left missing after mode-based playbook pruning.
- bootstrap_generate_playbook_repo - Keep cert-manager operator namespace (``cert-manager-operator``) distinct from the operand (``cert-manager``) so OperatorGroup create no longer 404s after creating only the operand ns.
- bootstrap_generate_playbook_repo - Load vault_rhbk.yml in NetBox/Grafana/BookStack/Quay/MinIO/Dev Hub OIDC (and related) playbooks so rhbk_admin_password resolves.
- bootstrap_generate_playbook_repo - Local component ordering expands nested Contoller workflows (e.g. ``ADO | RHBK Workflow`` → OAuth) so Deploy RHBK runs before Configure OAuth/RHBK; selection order is honored for ties and can be adjusted in the UI.
- bootstrap_generate_playbook_repo - Local component runs pass form ``htpasswd_idp_name`` / ``htpasswd_secret`` as extra vars so delete/add track the preflight Login button name even when group_vars are stale.
- bootstrap_generate_playbook_repo - Local no-AAP runner no longer forces ``-e state=present``, which overrode ``vars_openshift.yml`` and made Console Banner delete run as add.
- bootstrap_generate_playbook_repo - Mark ``ado-enable-realm-bootstrap`` as a non-recommended day-2 helper (Deploy RHBK / Deploy RHBK Realm already create and enable the realm).
- bootstrap_generate_playbook_repo - Never commit plaintext ``ado-preflight-*.json`` / ``ado-extra-vars.json`` / ``.vault_pass`` on git push; gitignore them and untrack if previously committed. Encrypted ``ado-preflight-*.json.vault.yml`` remains allowed.
- bootstrap_generate_playbook_repo - OpenShift Deploy RHBK playbook now ``set_fact``s ``install_rhbk_platform: openshift`` (and role vars) so stale ``vars_rhbk.yml`` cannot divert Contoller onto the standalone zip path.
- bootstrap_generate_playbook_repo - Seed ``ado-rhbk-api-pre_tasks.yml`` (and enable-realm / client-scope playbooks) into the Contoller project. Realm/client/mapper jobs imported that shared file but bootstrap never copied it, so Contoller failed with ``Unable to retrieve file contents``.
- bootstrap_generate_playbook_repo - Wait for cert-manager-webhook Deployment and Service endpoints (and retry ClusterIssuer create) before creating ``idm-acme``. Fresh Deploy no longer races ``no endpoints available for service cert-manager-webhook``.
- bootstrap_generate_playbook_repo - cert-manager playbook uses ``include_role`` with explicit operator/operand namespaces (``roles:`` params named ``name_space`` were ignored and only the operand NS existed).
- bootstrap_resolve_component - Always export ``name_space`` / ``app_namespace`` (and related) from the selected component registry so a flat inventory/group_vars value from another app (e.g. Virt ``openshift-cnv``) cannot make ACM uninstall/create in the wrong namespace.
- bootstrap_resolve_component - Always re-apply operator subscription identity vars (``operator_channel``, ``operator_name``, …) from the selected component so ACM ``release-2.x`` cannot leak into OpenShift Virtualization (or other operators) when Contoller inventory already defines ``operator_channel``.
- ci - Add ``infra.ado.grafana_upload_alerts`` to ``.ansible-lint`` ``mock_roles`` so standalone Grafana alert playbooks pass syntax-check.
- ci - Pin fakecloud to ``v0.44.10`` so Molecule jobs download the tagged release asset instead of querying GitHub's latest-release API.
- ci - Run ansible-lint offline so the certification checker does not try to install Automation Hub-only dependencies such as ``ansible.platform``.
- ci - Run the partner certification checker on pushes to ``main`` (including merges), on a daily schedule, or manually, instead of on every pull-request push.
- ci - Skip recursive include_role Jinja during production ansible-lint so the certification checker can complete.
- gitlab_install - Align bootstrap chart defaults with GitLab chart 10.3.2.
- gitlab_install - Align chart version fallback with supported ``10.3.2`` (operator rejects ``10.3.1``).
- grafana - Optional OpenShift or standalone install; content steps (datasources, folders, dashboards, alerts) run independently or config-only against an existing Grafana.
- grafana - Preflight tabs; datasources form (Prometheus URL/bearer and git/path JSON); General/root folder; Grafana API token/admin auth.
- grafana_create_datasource - Import datasource JSON from git/path; accept Grafana API token.
- grafana_upload_alerts - Admin basic auth fallback; clone git sources; independent Contoller JT.
- grafana_upload_dashboards - Always sanitize and truncate Grafana dashboard UIDs to 40 characters (schema-v2 ``metadata.name``). Long work-item names such as ``rhacs-vulnerability-dashboard.json__Security`` no longer cause ``uid too long, max 40 characters``. Also strip classic ``id`` from v2 upload specs.
- grafana_upload_dashboards - Enforce Grafana's 40-character UID limit with a hard regex slice. Jinja ``truncate(40)`` keeps a 5-character leeway, so names like ``rhacs-vulnerability-dashboard.json__Security`` (44 chars) were left unchanged and schema-v2 upload still returned ``uid too long, max 40 characters``.
- grafana_upload_dashboards - For Grafana root boards, omit ``folderUid`` / ``folderId`` entirely (empty uid and ``folderId: 0`` both returned ``folder not found`` on current Grafana).
- grafana_upload_dashboards - Remap all Prometheus datasource UIDs on ``pin``/``multi`` (Contoller exports use opaque UIDs, not only ``Openshift-*`` placeholders).
- grafana_upload_dashboards - Send schema-v2 dashboard ``spec`` as a JSON object (not a stringified YAML scalar) so Grafana accepts boards with ``elements`` (e.g. RHACS CVE report).
- grafana_upload_dashboards - Upload Grafana schema-v2 dashboards (``elements`` / no ``panels``) via ``/apis/dashboard.grafana.app/v2`` into the target folder (e.g. Security / RHACS boards).
- grafana_upload_dashboards - Upload root/General boards with ``folderId: 0`` instead of empty ``folderUid`` (Grafana returned ``folder not found``).
- install_rhbk - Fix cert-manager Certificate wait ``until`` using wrong register name (``ocp_rhbk_certificate_info`` vs ``install_rhbk_certificate_info``), which never saw Ready and retried until failure even when the Certificate was already issued.
- install_rhbk - Indent Jinja conditionals inside the standalone systemd unit ``content`` block so YAML parsers (sanity/ansible-lint) no longer treat ``{%`` as invalid tokens.
- install_rhbk - Use ``include_tasks`` (not static ``import_tasks``) for OpenShift vs standalone platform gates so Deploy RHBK on OpenShift no longer fails at playbook load on ``ansible.posix.firewalld`` from the unused standalone task file.
- install_rhbk - Wire correct native user-event metrics options (``event-metrics-user-enabled`` + optional feature ``user-event-metrics``) instead of the invalid ``event-metrics-user-events-enabled`` typo; do not enable them by default on RHBK ``stable-v26.0`` (crash-loop).
- netbox_oidc - Propagate the configured namespace and validate the existing installation prerequisite.
- ocp_absent_cleanup - Only finalize namespaces that are already ``Terminating`` (``ocp_absent_cleanup_finalize_only_terminating``, default true). Finalizing Active namespaces during every cleanup pass caused repeated ``Wait until finalized namespace is gone`` retry spam on absent.
- ocp_acm - Absent/heal hub cleanup now safeguards half-finished uninstalls: recreate the hub Namespace when MultiClusterHub is orphaned, force-remove ``multiclusterhub-operator-validating-webhook`` before DELETE (admission otherwise blocks delete when the webhook Service is gone), clear finalizers, and re-request delete so the wait loop does not sit with no ``deletionTimestamp``.
- ocp_acm - After MultiClusterHub create, wait for ``Running``, keep the ``console`` component enabled, and enable OpenShift Console plug-ins ``acm`` and ``mce`` by default so Fleet Management / All Clusters appears in the web console (operator-only install left the UI hidden).
- ocp_acm - Hard-fail when MultiClusterHub/MultiClusterEngine remain after hub cleanup (``Confirm … removed`` no longer uses ``failed_when: false``). Present previously continued and waited for Running on a Terminating MCH.
- ocp_acm - Harden ``state=absent`` to remove MultiClusterHub plus related hub objects (MultiClusterEngine, ClusterManager, ``local-cluster`` ManagedCluster), clear stuck uninstall finalizers, and drop known ACM validating webhooks whose backing Service is already gone.
- ocp_acm - On ``state=present``, detect Uninstalling MultiClusterHub / MultiClusterEngine and finish that uninstall first (``ocp_acm_heal_stuck_uninstall``, default true), ensure a missing ``local-cluster`` Namespace when the ManagedCluster exists, wait for MultiClusterHub ``Running``, and enable Fleet Management Console plug-ins ``acm`` and ``mce``.
- ocp_acm - Refuse ``state=present`` install/wait when MultiClusterHub is still Uninstalling/deleting; wait failure message now reports phase and deletionTimestamp.
- ocp_acm - Skip MultiClusterHub console-component patch when console is already enabled so present/workflow reruns stay idempotent (rewriting ``overrides.components`` without ``configOverrides`` was always ``changed`` and could bounce MCH back to Installing).
- ocp_acs - Omit empty storageClassName on PVC ensure so bound claims are not invalidated.
- ocp_acs - When storage is unset, omit storageClassName on PVC ensure instead of patching empty string onto bound claims. Do not invent a cluster default StorageClass.
- ocp_default_ingress_cert - Fix PEM normalize register/fail variable name mismatch (``ocp_default_ingress_cert_pem_normalize``) that always surfaced ``unknown openssl/normalize error``.
- ocp_devspaces - Do not overwrite ``custom_samples`` ConfigMap with the icon-less ``default_devfile_url`` sample when custom samples are set.
- ocp_devspaces - Drop ``#!/usr/bin/env python3`` shebang and executable bit from ``devworkspace_status_exporter.py`` so ansible-test sanity shebang checks pass (container runs ``python3 /app/exporter.py``).
- ocp_devspaces - Longer CSV wait and assert that reports only Dev Spaces CSV phases (not unrelated CSVs in openshift-operators).
- ocp_devspaces - Longer CheCluster wait and clearer failure when ``cheURL`` never appears.
- ocp_devspaces - Status exporter ClusterRole now force-converges with ``pods`` get/list and ``pods/exec`` get/create. Incomplete live ClusterRoles (devworkspaces-only) caused empty ``devworkspace_vscode_extension`` metrics even when the exporter Deployment was Running. ConfigMap updates force-replace and a pod template checksum annotation rolls the Deployment when the script changes.
- ocp_devspaces - Use the v2 networking hostname and share desired identity with readiness lookup.
- ocp_htpasswd_admin - After updating the htpasswd Secret, roll ``oauth-openshift`` and wait for the authentication operator. Contoller jobs were succeeding while console login kept failing because oauth pods never reloaded the new Secret (wait only ran when the OAuth IdP CR changed). Still uses Ansible ``password_hash('bcrypt')`` — no EE package install.
- ocp_htpasswd_admin - Default ``mappingMethod`` to ``add`` and refresh the existing HTPasswd IdP in place. Stale Identity ``htpasswd:admin`` with IdP ``htpasswd-admin`` caused console ``Could not create user`` under ``claim``. Also delete leftover ``htpasswd:<user>`` Identities when the IdP name is ``htpasswd-admin``.
- ocp_htpasswd_admin - Default ``state`` to ``present`` so local/no-AAP runs (which omit Contoller survey ``state``) no longer fail on ``state is undefined``.
- ocp_htpasswd_admin - Hash all HTPasswd users in one step so secondary users (for example ``chaddie``) are written into the secret, not only the first username.
- ocp_htpasswd_admin - Hash all htpasswd users via a single stdin Python job that emits the secret body and username list, avoiding Jinja ``| keys`` and looped ``set_fact`` drops that left only the first user (e.g. ``admin``) in the OpenShift secret.
- ocp_htpasswd_admin - Keep htpasswd hashing on system libcrypt (stdlib
  ``crypt`` or ctypes to libxcrypt) so Contoller EEs do not need a
  ``bcrypt`` Python package. Restores Python 3.13+ where stdlib ``crypt``
  was removed.
- ocp_htpasswd_admin - On ``state=absent``, remove only the configured Login button IdP; refuse when that name is missing but other HTPasswd IdPs exist (no more silent delete of default ``htpasswd-admin``).
- ocp_htpasswd_admin - Re-apply the OAuth HTPasswd IdP when ``fileData.name`` (secret) differs, not only when ``mappingMethod`` differs.
- ocp_htpasswd_admin - Replace invalid Jinja ``| keys`` filter in the hashed-user assert with ``dict2items`` so multi-user add/replace no longer fails after hashing.
- ocp_htpasswd_admin - Revert Contoller EE package install / ``htpasswd -nbB`` hashing. Restore Ansible ``password_hash('bcrypt')`` which the supported EE already provides; Contoller pods cannot install ``httpd-tools``.
- ocp_htpasswd_admin - ``state=absent`` now removes the IdP named in ``htpasswd_idp_name`` (and matching ``htpasswd_secret``), not the hardcoded ``htpasswd-admin`` fallback.
- ocp_minio - Build Service ports as real integers so the API rejects string ports no longer occur.
- ocp_minio - Create Service with native YAML and flat selector (fix empty-name patch / nested matchLabels).
- ocp_minio - Render Service ports as YAML integers with non-native templating.
- ocp_mtv - Default ``mtv-operator`` channel to ``release-v2.12`` (catalog current); ``release-v2.8`` caused ``ConstraintsNotSatisfiable`` when that channel is absent from redhat-operators.
- ocp_namespace - On ``present``, wait out and force-finalize a Terminating namespace before create (fixes OperatorGroup Forbidden ``NamespaceTerminating`` after cert-manager absent). On ``absent``, wait for deletion and finalize if stuck.
- ocp_namespace - On ``state=present``, sweep a Terminating namespace with ``ocp_absent_cleanup`` before create and fail if the namespace remains Terminating (avoids OperatorGroup Forbidden after reinstall).
- ocp_namespace - Prefer ``ocp_namespace_name`` over host fact ``name_space`` so dual-namespace installs (cert-manager-operator vs cert-manager) create the correct Namespace on Contoller.
- ocp_namespace - Shorten delete wait and always force-finalize when the namespace remains (common on ACM clusters where content is gone but discovery reports failure).
- ocp_oidc_auth - Require a CA for OpenShift Keycloak OIDC (prefer openshift-config-managed default-ingress-cert, then Keycloak TLS ca.crt/tls.crt). Set openID.ca so oauth-server can apply the IdP; fail the JT if no CA is found instead of succeeding with a hidden IdP.
- ocp_operator_subscription - On ``state=absent``, run the absent-cleanup gate with ``ocp_absent_cleanup_finalize=false`` so subscription uninstall sweeps OLM leftovers without deleting the namespace (``ocp_namespace`` owns that step).
- ocp_operator_subscription - ``state=absent`` now deletes the Subscription and matching ClusterServiceVersions (and related InstallPlans). Previously only the Subscription was removed, so the operator stayed in Installed Operators.
- ocp_operatorgroups - Default ``state`` to ``present`` so local/non-AAP component runs (which omit ``-e state=`` so vars-file deletes still work) no longer fail with ``'state' is undefined``.
- ocp_operatorgroups - On ``state=absent``, delete the OperatorGroup without requiring the namespace to still exist, wait for removal, and fix the already-absent debug message Jinja precedence that printed boolean false.
- ocp_quay - Handle an omitted OIDC issuer during fallback evaluation.
- ocp_quay - Resolve OIDC issuer without self-referencing an undefined ``ocp_quay_oidc_issuer_url`` fact.
- ocp_quay / ocp_minio - Apply cluster-resolved StorageClass into storage before assert.
- ocp_rhbk_client_secrets - Fix cluster admin Secret decode after rename so OIDC JTs can fall back when vault password is unset.
- ocp_virtualization - Set ``operator_deployment_pattern`` to ``hco-operator`` in component defaults and the deploy playbook seed so ``ocp_wait_operator`` matches the real HCO Deployment (CSV package ``kubevirt-hyperconverged`` is not a Deployment name).
- ocp_virtualization - ``state=absent`` deletes HyperConverged first, then subscription/OperatorGroup/namespace (same teardown order as ACM).
- ocp_virtualization_install - Wait for HyperConverged ``Available=True`` after the CSV reaches ``Succeeded``. A Succeeded CSV alone no longer marks virtualization ready.
- ocp_wait_operator - Require matching CSV ``status.phase == Succeeded`` before treating an operator as installed (avoids false success when only unrelated AllNamespaces CSVs are listed in the operator namespace).
- ocp_wait_operator - Skip wait tasks when ``state`` is not ``present`` via a portable ``when`` + ``block`` gate. Do not use ``meta: end_role`` (ansible-core 2.18+ only); older Execution Environments fail with ``invalid meta action requested: end_role`` even on ACM/Virt install (``state=present``).
- preflight / infra.ado - Remove hardcoded lab hostname defaults. Hostnames must come from the form, inventory, or survey — never silent defaults.
- rhbk_client_scope - Stop folding Keycloak mapper URLs across lines with ``>-`` after ``/client-scopes/``. YAML inserted a space before the scope UUID (``.../client-scopes/ <uuid>/...``), so Contoller failed with ``URL can't contain control characters``.
- rhbk_realm - Prefer ``ocp_rhbk_hostname`` for the admin API wait when ``install_rhbk_platform`` is ``openshift``.

Documentation Changes
---------------------

- Convert relative documentation links to absolute GitHub blob URLs under
  ``https://github.com/redhat-cop/infra.automation-development-office/blob/main/``
  in ``README.md`` and remaining collection docs.
- Update repository, documentation, homepage, and issues URLs from
  ``Automation-Development-Office/ado`` to
  ``redhat-cop/infra.automation-development-office`` in ``galaxy.yml``,
  ``README.md``, ``CODE_OF_CONDUCT.md``, and the Developers Guide.
- bootstrap_controller - Clarify Admin HTPasswd JT survey labels so ``htpasswd_action`` (add/replace/remove users) is distinct from ``state`` (present keeps the Login button, absent deletes the IdP).
- capsule_install - Documented firewall, DNS, and custom certificate generation tasks and DNS variables.
- docs - Restored collection README CI badges, certification badge, and role documentation links to ``redhat-cop/infra.automation-development-office``.
- install_rhbk - Document that login fail reason is the built-in ``error`` label on ``keycloak_user_events_total``.
- ocp_acm - Document robust absent/present behavior, heal flag, and Fleet Management console plug-in defaults.
- ocp_nfs_storage - Document NFS server/share/StorageClass variables and the preflight ``nfs_csi`` / ``nfs_server`` / ``nfs_share`` bootstrap contract so ADO Assistant README search finds NFS CSI install guidance.
- ocp_nfs_storage - Prefight UI now exposes NFS CSI under OpenShift Options; README already documents the JSON contract.

v1.4.0
======

Minor Changes
-------------

- Preflight bootstrap (ado-preflight-ui) — Replace the single git overwrite checkbox with a Git overrides section: optional ``group_vars/all/<env>``, job/workflow templates, or full re-clone wipe. Default (all unchecked) keeps the pod clone and only commits incremental bootstrap changes.
- ado-preflight-ui - Hub Collections multi-select for additional playbook collections; Galaxy credentials shown as tabs.
- ado-preflight-ui / bootstrap_controller - Restored Hub checkbox ``Install additional collections that are requirements for playbooks`` (``aap.hub_publish_preflight_collections``). Publishes baked preflight tarballs other than ``infra.ado`` into Hub validated content (kubernetes.core, redhat.openshift, community.general, community.grafana, grafana.grafana, ansible.controller, awx.awx, infra.controller_configuration, infra.aap_configuration, ansible.platform, ansible.hub, and containers.podman when present).
- bootstrap_generate_env_vars / bootstrap_generate_playbook_repo - ``ansible_dispatch_ignore_galaxy_cert`` defaults to false; preflight Galaxy tab checkbox opts in to ``GALAXY_IGNORE_CERTS`` and ``[galaxy] ignore_certs`` for lab self-signed Hub TLS.
- bootstrap_generate_playbook_repo - Add ``amazon.aws`` to Hub preflight publish catalog (``infra.ado`` declares it in ``galaxy.yml``; Contoller sync fails without it on Hub).
- bootstrap_generate_playbook_repo - Add ``ansible.posix``, ``community.hashi_vault``, and ``freeipa.ansible_freeipa`` to Hub publish manifest (preflight tarball + Contoller requirements when selected).
- bootstrap_generate_playbook_repo - Expand Hub preflight publish catalog with RH certified (``redhat.satellite``, ``redhat.rhel_idm``, ``redhat.rhel_system_roles``) and runtime deps (``infra.aap_utilities``, ``infra.rhacs_configuration``, ``ansible.utils``, ``community.kubernetes``) so Private Hub can be seeded when remotes are empty.
- galaxy.yml - Declare public Galaxy runtime collection dependencies (kubernetes.core, community.general, and others) with PEP 440 version ranges; document Automation Hub-only collections (including ``ansible.controller`` and ``hashicorp.vault``) excluded from ``dependencies`` per Red Hat collection publishing practice.
- install_rhbk - Standalone RHBK zip may come from HTTP/Satellite URL, git repo (cloned on the Keycloak host), or bootstrap ``files/`` upload; unpack always runs on the host.

Bugfixes
--------

- Accept HTTP 401 or 403 from the unauthenticated Automation Hub published-API probe in verify-automation-hub.sh. Red Hat Hub normally returns 401 without a token (auth required); 403 is tolerated because upstream proxies or API gateways sometimes classify missing credentials as Forbidden instead of Unauthorized. Either status still confirms the URL is reachable and not anonymously open, while 200 would indicate a misconfiguration and 5xx still fails the check. Galaxy remains 200-only; authenticated ansible.platform install remains the definitive Hub token test.
- Add ansible-galaxy install retries and a shared Molecule collections cache job to reduce Galaxy 504/resolver flakes in CI (matrix runs fully parallel; cache replaces throttling via max-parallel).
- Fix bindep platform profiles and always install libsystemd-dev and libkrb5-dev before ade pip requirements (avoids empty bindep match skipping the apt fallback; gssapi from ansible.eda needs krb5-config).
- Forward Automation Hub Galaxy server env vars through tox-ansible so sanity and unit jobs resolve certified collection dependencies from console.redhat.com.
- Install native build dependencies before tox ade install so sanity and unit jobs can resolve Hub collection Python requirements such as systemd-python.
- Preflight bootstrap (ado-preflight-ui) — Superseded by git.overrides (see git-overrides-preflight fragment). Incremental mode reuses the pod clone, preserves existing files unless a Git override scope is selected, and passes generate_env_vars_force=false by default.
- Remove unused variable from verify-automation-hub.sh so ansible-test shellcheck sanity passes.
- Retry ade install up to three times in tox commands_pre to absorb transient Galaxy dependency resolution failures under parallel CI matrix load.
- Use POSIX sh for ansible-galaxy-with-retry.sh so the ansible-lint container job can run collection install (Alpine image has no bash).
- ado-preflight-ui - Git Configuration collects Bitbucket username and validates it before bootstrap when Controller apply is enabled.
- bootstrap_controller - After ansible.hub staging upload succeeds, Pulp URI calls now use ``Authorization: Token`` with the same Hub/OAuth token that authenticated ``ah_namespace``/``ah_collection`` (or admin basic). Bearer Contoller OAuth was ignored on some gateways (``Authentication credentials were not provided``) when resolving pulp hrefs after upload.
- bootstrap_controller - Always force a Controller project sync during full bootstrap so preflight picks up git changes; only treat sync as fatal when the project had no prior successful update and git revision did not advance.
- bootstrap_controller - Empty Hub preflight collection name list publishes none (not every candidate).
- bootstrap_controller - Fix ``NameError: name 'false' is not defined`` when generating job templates. The force-overwrite flag is now emitted as Python ``True``/``False`` instead of JSON ``true``/``false``.
- bootstrap_controller - Fix project sync failure collection when loop results omit the ``skipped`` attribute.
- bootstrap_controller - Fix project sync failure collection when loop results omit the ``skipped`` attribute.
- bootstrap_controller - Fix pulp repository lookup URL for preflight Hub publish (YAML ``>-`` inserted a space before ``?name=``).
- bootstrap_controller - Fix undefined ``bootstrap_controller_hub_uri_oauth`` when publishing Hub collections (``set_fact``/block ``vars`` cannot reference sibling keys in the same task).
- bootstrap_controller - Hub Pulp ``ansible.builtin.uri`` calls use ``Authorization: Token`` (matching ``ansible.hub`` ``ah_token``) instead of ``Bearer``, and omit admin user/password when a Hub API token is set.
- bootstrap_controller - Hub namespace/publish now probes ansible.hub auth modes in order (Hub / Galaxy API token, Contoller OAuth, admin basic). ansible.hub hardcodes ``Authorization: Token``, so Contoller Gateway OAuth that only works as Bearer no longer hard-fails ``ah_namespace`` on AAP 2.6 gateways. Raw Pulp URI calls continue to use Contoller OAuth Bearer (or basic).
- bootstrap_controller - Hub publish/namespaces on gateway AAP now use Contoller OAuth (falling back to Hub API token only when OAuth is unset). The Hub User Access / Galaxy API token cannot authorize ``/api/galaxy/v3/namespaces/`` or collection upload on unified Gateway, which caused HTTP 401 during hub-only runs.
- bootstrap_controller - On hub-only runs, ensure the General Controller organization exists before Hub publish when Galaxy credentials or Hub EE Controller objects are enabled.
- bootstrap_controller - Project sync failure message no longer references hardcoded ``CKTEST-project``; uses the actual failing project name(s).
- bootstrap_controller - Put Hub pulp/content lookup URLs on one line so YAML ``>-`` does not insert spaces before ``?``/``&`` (breaks every preflight collection publish, not just repo lookup).
- bootstrap_controller - Skip Galaxy credential create/attach when Hub token is missing.
- bootstrap_controller - Skip ``infra.ado`` Hub publish when the version already exists in validated unless force is set; never force additional preflight collections; tolerate pulp promote 500 when version is already validated.
- bootstrap_controller - Split project sync tasks out of ``apply_aap_25_plus.yml`` to satisfy ansible-lint max-tasks and fix Hub publish URL line-length failures.
- bootstrap_controller - Stop falling back to Controller OAuth for Hub publish; require ``vault_galaxy_hub_token``.
- bootstrap_controller - Wait for collection versions to appear in Hub staging before pulp move; retry move and fall back to copy when Hub returns HTTP 500 (e.g. ``community.grafana`` promote race).
- bootstrap_controller — Honor ``bootstrap_controller_generate_aap_configs_force_job_workflows`` when generating ``configs/job_templates`` and ``configs/workflows`` (skip overwrite, prune, and in-place workflow rewrites when false).
- bootstrap_generate_env_vars - Admin HTPasswd preflight values now also land in ``vault_htpass_admin.yml`` / ``vars_htpass_admin.yml``, not only ``vault_openshift.yml``.
- bootstrap_generate_env_vars - Controller Source Control credentials for Bitbucket use ``git.username`` plus ``git.token`` instead of hardcoded ``oauth2``, which Bitbucket Server rejects during project sync.
- bootstrap_generate_env_vars - Galaxy credential URLs use Hub hostname; container registry credential can be created for EE push without enabling full Galaxy setup.
- bootstrap_generate_env_vars - Galaxy/Hub API credentials and org attachments are emitted only when ``galaxy_setup_enabled`` is true and ``galaxy_hub_token`` is non-empty; hub-only publish no longer pushes lab Galaxy creds.
- bootstrap_generate_env_vars - Stop mapping unused RHN org/activation key into standalone RHBK vars; prefer explicit ``standalone_zip_source``.
- bootstrap_generate_env_vars - Write ``vault_galaxy_hub_token`` from preflight only; Galaxy creds no longer default to Controller OAuth/password.
- bootstrap_generate_playbook_repo - HTPasswd bootstrap playbook loads OpenShift vault/vars so ``htpasswd_users`` and ``htpasswd_action`` are available to the JT.
- bootstrap_generate_playbook_repo - Stop listing ``infra.aap_utilities`` and ``infra.rhacs_configuration`` in Contoller ``collections/requirements.yml`` (Private Hub cannot resolve them and project sync fails). Bundle on the EE or publish to Hub when those JTs need them.
- bootstrap_generate_playbook_repo — Default ``bootstrap_generate_playbook_repo_force`` to false; preflight passes true only when Git override (all) is selected.
- ocp_htpasswd_admin - Fail fast when ``htpasswd_users`` is empty instead of skipping secret/OAuth creation and reporting success.
- rhbk_setup_mapper - Same folded-URL fix for Keycloak components query URLs.

Documentation Changes
---------------------

- ado-preflight-ui - Clarify that Contoller OAuth publishes to Hub on gateway AAP; Hub / Galaxy API token is for org Galaxy credentials and registry pulls.

v1.3.0
======

Major Changes
-------------

- install_aap - Stop creating a standalone ``AutomationController`` CR. Delegate ``present`` to ``infra.ado.aap_ocp_install`` (vendored ``infra.aap_utilities.aap_ocp_install``, same path as Contoller bootstrap) and ``absent`` to that role's ``reset_stale_database`` tasks. Callers must supply ``aap_ocp_install_*`` vars instead of the old ``ocp_aap26_*`` / ``AutomationController`` interface.

Minor Changes
-------------

- Add ado-aap-rhel-install-bootstrap.yml for non-OpenShift AAP installs.
- Remove vendored infra.ado.aap_ocp_install and aap_ocp_install_upstream; Contoller/playbooks call infra.ado.install_aap instead.
- Restore archived kube descheduler role tasks with install/remove KubeDescheduler CR support after operator subscription.
- Wire OpenShift Descheduler (`infra.ado.ocp_descheduler`) into bootstrap workflow, preflight configuration (instance name, interval, profiles), and env var generation.
- acs_report - Fetch Central export with ``ansible.builtin.get_url`` (no ``curl``). Parser runs via ``python3`` on the downloaded NDJSON so ``ee-supported-rhel9`` does not need extra OS packages.
- acs_report - Optional CVE enrichment via acs-cve-plugin (`acs-cve enrich-rows`) on RHACS scrubbed CSVs.
- acs_upload_policies - Apply policy JSON via infra.rhacs_configuration.rhacs_policy (export bundles via rhacs_policy_import); report configs still use Central REST.
- ado-preflight-ui - ACS config panel toggles for acs-cve-plugin enrichment when acs_report is selected.
- ado-preflight-ui - Apply OpenShift apps_domain to zabbix, dev_hub, bookstack, and netbox hostnames when components are selected.
- ado-preflight-ui - Copy Hub tarball to ``/workspace/infra-ado-*.tar.gz`` preserving the galaxy artifact name.
- ado-preflight-ui - Default Grafana OIDC on when Grafana and RHBK are both selected.
- ado-preflight-ui - Dev Hub form with GitLab token field; auto-populates from Git bootstrap token.
- ado-preflight-ui - Fix dev_hub route prefix (backstage-{instance}-rhdh) and define STALE_APP_HOSTNAME_DEFAULTS for lab hostname rewrites.
- bootstrap - Add rhel_system_roles meta-component that expands selected system roles into Contoller playbooks/JTs calling redhat.rhel_system_roles.* directly (no new infra.ado wrappers).
- bootstrap / preflight-ui - Register MinIO in component map, env generation, Controller JT, and preflight form (OIDC + console/API hostnames).
- bootstrap_controller - Add ``ADO | RHBK Workflow`` and ``ADO | Grafana Workflow`` sub-workflows; OpenShift workflow calls them instead of inline JT chains.
- bootstrap_controller - Added ADO Alt Routes Workflow and split route JTs/playbooks; OpenShift workflow ends with Print ADO Routes and optional Alt Routes Workflow.
- bootstrap_controller - Component sub-workflows (install then optional OIDC/SAML JT) for Quay, MinIO, Dev Hub, BookStack, NetBox, and Zabbix; OpenShift workflow uses workflow nodes instead of single deploy JTs.
- bootstrap_controller - Extend RHEL STIG job template survey with engine, RHEL 10 profile, and CaC remediate toggle.
- bootstrap_controller - Gate Grafana datasource/folder/dashboard/alternate-route job templates on preflight ``component_options.grafana``.
- bootstrap_controller - Gate RHBK LDAP group mapper JT on ``group_mapper`` / ``client_mappers`` options.
- bootstrap_controller - Grafana workflow adds optional JTs for OIDC, email/SMTP, datasource, folders, dashboards, and alternate route (preflight-gated).
- bootstrap_controller - Job template and workflow node **ADO | ACS RHACS Report (CVE Enriched)**.
- bootstrap_generate_env_vars - Add ``rhdh_client`` Keycloak preset for Developer Hub OIDC bootstrap.
- bootstrap_generate_env_vars - Emit ``stig_engine`` and ``rhel_stig_cac_remediate`` in generated ``vars_stig.yml``.
- bootstrap_generate_env_vars - Export dev_hub keycloak realm/client/instance and MinIO OIDC/storage vars from preflight JSON.
- bootstrap_generate_env_vars - Gate discover-routes print on checkbox; overlay writes vars_routes.yml from preflight route settings.
- bootstrap_generate_env_vars - Gate quay_oidc, minio_oidc, dev_hub_oidc, bookstack_oidc, netbox_oidc, and zabbix_saml on component_options selections.
- bootstrap_generate_env_vars - Wire ACS Central route hostname to ``ocp_acs_hostname``; OpenShift OAuth/LDAP IdP names from preflight ``openshift.oauth_rhbk`` / ``openshift.ldap_auth``.
- bootstrap_generate_playbook_repo - STIG hardening playbook branches on ``stig_engine`` (``cac`` vs ``system_role``).
- bootstrap_generate_playbook_repo - Split Grafana OpenShift playbooks into install, datasource, folders, and dashboards steps.
- bootstrap_resolve_component - Default ACS report CVE enrichment flags in components_defaults.
- capsule_install - Added storage configuration by reusing ``infra.ado.satellite_install`` ``storage_config`` with Capsule LVM variables.
- grafana / components_defaults - Enable Grafana Keycloak OIDC by default (``grafana-client``).
- grafana_install - Split install vs OIDC vs email configure scopes; patch existing Grafana CR for optional steps.
- infra.ado.ocp_alt_routes - Support default route labels, custom alternate route names, and ingress-controller router labels.
- infra.ado.ocp_quay, ocp_minio, ocp_dev_hub, bookstack_openshift, ocp_zabbix - Split install vs auth configure paths using install_scope flags.
- install_aap - Dispatch OpenShift installs to infra.aap_utilities.aap_ocp_install and RHEL installs to aap_setup_download / prepare / install; keep ADO Fernet reset and license attach helpers.
- install_elastic / components_defaults - Create lab Kibana/ES user (``kibana`` / ``eck_lab_password``) after cluster Ready.
- ocp_acs - Best-effort OpenShift OAuth auth provider after Central install.
- ocp_dev_hub - Mount ``rhdh-app-config`` via Backstage ``appConfig.configMaps`` and inject ``rhdh-secrets`` through ``extraEnvs.secrets`` (v1alpha5) so Keycloak OIDC actually loads. Omit empty GitLab integration / catalog URL blocks.
- ocp_minio - New MinIO OpenShift component (Deployment, PVC, API/console Routes, Keycloak OIDC console login with policy claim mapper).
- ocp_virtualization - Delegate VirtualMachine create to infra.openshift_virtualization_ops.vm_provision; keep Multus NAD and DataSource dataVolumeTemplates build in ADO.
- preflight / bootstrap_generate_env_vars - RHBK OpenShift TLS mode is selectable (edge default, cert-manager opt-in, or copy default ingress). cert-manager is never the default; issuer kind/name fields appear when cert-manager is chosen.
- preflight-ui - Alternate Routes tab with Print Alternate Routes, Add Alternate Route, and Add Ingress with Route sub-options; Discover Routes tab supports all routes, namespace list, or selected-app namespaces.
- preflight-ui - Expose RHEL System Roles under RHEL components with nested role checkboxes as config options.
- preflight-ui - Quay, MinIO, Dev Hub, BookStack, NetBox, and Zabbix get Grafana-style optional OIDC/SAML checkboxes; auto-enabled when RHBK is selected.
- rhel_stig_cac - Add DISA STIG Compliance-as-Code role for RHEL 8, 9, and 10 using OpenSCAP and scap-security-guide.

Bugfixes
--------

- Controller projects always use Hub for collections — git keeps only collections/requirements.yml (Hub names); vendored collection trees are never written to git and overwrite clears collections/ansible_collections.
- Fix OpenShift bootstrap playbooks for ACM and cert-manager so they
  create the namespace, OperatorGroup, and Subscription (and wait for the
  operator) before applying operands. ``Deploy cert-manager`` previously
  only ran ``ocp_routes``, which left IdM ACME ClusterIssuer failing on a
  missing webhook service; ``Deploy ACM`` previously applied MultiClusterHub
  without creating ``open-cluster-management``.
- Manifest maps preflight-ui/collections tarballs to Galaxy names for Hub publish and Controller requirements.
- OpenShift workflow - Cert/ingress then RHBK then OIDC then apps; wire DevSpaces and Web Terminal; converge to route print.
- Playbooks (quay, minio, grafana) - Remove duplicate RHBK secret fetch pre_tasks; roles own OIDC secret resolution. Add vars_rhbk.yml to Quay.
- Quay Keycloak login uses Database internal auth plus KEYCLOAK_LOGIN_CONFIG (AUTHENTICATION_TYPE OIDC crashes migration). RHBK realms default to enabled=true in rhbk_realm, components_defaults, env-var generation, and preflight UI so OIDC apps do not hit Realm not enabled.
- Quay Keycloak redirect URIs corrected to /oauth2/keycloak/callback paths and Quay config sets PREFERRED_URL_SCHEME=https plus EXTERNAL_TLS_TERMINATION so login no longer sends http redirect_uri (Invalid parameter redirect_uri).
- Quay supports Keycloak OIDC via KEYCLOAK_LOGIN_CONFIG; client secrets are fetched with ocp_rhbk_client_secrets. MinIO playbook pre-fetches secrets. OpenShift workflow adds BookStack, MinIO, and NetBox OIDC. RHBK client presets expanded (Quay, Dev Hub, Zabbix, Kibana, Kafka). Dev realm defaults to enabled; Dev Hub skips TLS verify for lab Keycloak; Zabbix admin password defaults to redhat123.
- RHBK API playbooks (realm, client, mapper, scopes, EntraID) — shared ``ado-rhbk-api-pre_tasks.yml`` drops OpenShift ``K8S_AUTH_*`` env, resolves standalone VM hostname/URL (``http://host:8080`` or HTTPS), and asserts admin API creds only.
- Update ACM default operator channel from ``release-2.14`` to
  ``release-2.17``. Current ``redhat-operators`` catalogs no longer publish
  2.14, which left the ACM Subscription in ``ResolutionFailed`` and
  ``ocp_wait_operator`` spinning on a missing CSV.
- aap_ocp_install - Force ``aap_ocp_install_reset_database=true`` in the bootstrap playbook (Contoller vars left it false so Fernet reset skipped).
- aap_ocp_install - Resolve component defaults in the AAP playbook so ``aap_ocp_install_reset_database=true`` actually runs; fail fast when gateway pods never become Ready (Fernet InvalidToken / 503).
- aap_ocp_install_upstream - Platform/Controller/EDA/Hub route readiness waits no longer require strict TLS verify + HTTP 200 only. Lab Contoller EEs often fail forever on self-signed apps certs or gateway 302 to /login; accept 200/302 (UI) and 200/401 (API) with validate_certs default false.
- bookstack_openshift - Do not fail deploy when pod exec for admin password reset is blocked (DevWorkspace webhook).
- bookstack_openshift - Resolve OIDC issuer into bookstack_openshift_oidc_issuer_resolved when Keycloak or RHBK issuer survey fields are empty.
- bookstack_openshift - Run MariaDB as UID/fsGroup 999 so PVC data dir is writable under anyuid on OpenShift (fixes CrashLoop Permission denied on /var/lib/mysql).
- bootstrap_controller - Apply workflow job templates in a separate Controller dispatch from job templates so a job template failure (for example transient DNS during async apply) no longer skips workflow node rebuild after ``destroy_current_nodes``.
- bootstrap_controller - Create Contoller organizations before Galaxy/Hub credentials exist, then attach ``galaxy_credentials`` after credential dispatch so org create does not fail with ``CKTEST-validated returned 0 items``.
- bootstrap_controller - Do not fail a successful Hub publish when Contoller Galaxy/org attach 401s. Galaxy attach only runs when ``galaxy_setup_enabled`` is true (not inferred from leftover git credential YAML).
- bootstrap_controller - Fix early config load gate to honor ``bootstrap_controller_apply_aap_configs`` (was referencing unset ``bootstrap_apply_aap_configs``).
- bootstrap_controller - Force infra.ado Hub collection update deletes the existing version (auto_approve false), waits for async delete, uploads to validated with auto_approve false (staging approve path is broken), and verifies the version exists on Hub before succeeding.
- bootstrap_controller - Hub-only publish no longer touches git or Controller project sync; requirements.yml and vendored-tree cleanup happen only on full bootstrap (generate_playbooks).
- bootstrap_controller - Hub-only runs force manual git before and after loading ``aap_config_vars.yml``; block playbook git-push when hub-only.
- bootstrap_controller - Implement preflight tarball publish to Hub validated: loop manifest tarballs from /opt/ado-collections, upload to staging, pulp-move to validated when missing (infra.ado excluded; already published separately).
- bootstrap_controller - Keep galaxy filename ``infra-ado-*.tar.gz`` for Hub upload (``ado-collection-artifact.tar.gz`` parsed wrong namespace/name).
- bootstrap_controller - On hub-only runs, skip Contoller org create from stale configs before Hub publish. Prefer ``vault_galaxy_hub_token`` for Hub API auth.
- bootstrap_controller - Pass ``galaxy_credentials`` when creating/updating organizations so Hub/Galaxy org attachments are not left unset on full bootstrap runs.
- bootstrap_controller - Prefix Hub publish task facts with ``bootstrap_controller_`` and fix line-length for pulp API URLs.
- bootstrap_controller - Publish the preflight pod tarball to Hub instead of rebuilding from extracted source (avoids artifact drift).
- bootstrap_controller - Remove staging upload debug task that crashed Jinja after a successful Hub import.
- bootstrap_controller - Resolve machine credential placeholder in job templates that used an inline Jinja ``default()`` expression (Register Host to Satellite, standalone GitLab/Grafana/RHBK) so AAP receives ``DEV-machine`` instead of raw template text.
- bootstrap_controller - Upload infra.ado to Hub ``staging`` then move into the target repository (e.g. ``validated``). Pipeline-approved repos reject direct uploads; prior direct-to-validated uploads returned changed but never appeared in Hub UI.
- bootstrap_controller - Verify promoted collection version via Hub Galaxy API before succeeding.
- bootstrap_generate_env_vars - Auto-enable ``rhbk_client_scopes`` when any OIDC app (Grafana, Quay, OpenShift OAuth, etc.) is selected; seed ``groups`` default scope on RHBK clients.
- bootstrap_generate_env_vars - Create ``<org>-RHEL-Inventory`` when Satellite ``satellite_client_tools`` is selected so ``Register Host to Satellite`` job templates resolve their inventory even when dynamic inventory is disabled. Dynamic inventory sources still attach only when dynamic inventory is enabled.
- bootstrap_generate_env_vars - Default ACS hostname from ``central.<apps_domain>`` when unset in preflight JSON.
- bootstrap_generate_env_vars - Emit Quay OIDC issuer from RHBK preflight; map Dev Hub ``gitlab_token`` into vault.
- bootstrap_generate_env_vars - Enable Grafana OIDC when RHBK is selected; stop overwriting OpenShift GitLab hostname with standalone VM defaults.
- bootstrap_generate_env_vars - Fix ``bootstrap_generate_env_vars_rhel_use_existing_inventory`` undefined error by evaluating RHEL inventory need after existing-inventory vars are resolved.
- bootstrap_generate_env_vars - Fix preflight vault encryption when ``ANSIBLE_VAULT_PASSWORD_FILE`` is set (``vault-ids default,default``) by unsetting the env var and passing ``--encrypt-vault-id default``.
- bootstrap_generate_env_vars - Hub-only and standalone AAP runs ignore ``git.auto_push: true`` in imported preflight JSON; generated ``aap_config_vars.yml`` always uses manual git mode.
- bootstrap_generate_env_vars - Keep Contoller org ``galaxy_credentials`` attachments when ``galaxy_setup_enabled`` is false so Contoller project sync can still pull Hub/Galaxy collections listed in ``collections/requirements.yml`` (e.g. ``community.grafana``). Credential object create/update remains gated by galaxy setup; attach_to_org list is always applied.
- bootstrap_generate_env_vars - Map preflight hostnames to dev_hub_hostname, zabbix_hostname, and bookstack_route_host during merge_component.
- bootstrap_generate_env_vars - Map vault aap_admin_password to aap_ocp_install_admin_password for license attach.
- bootstrap_generate_env_vars - Move preflight overlay Python out of inline shell heredoc; fixes ``Argument list too long`` (errno 7) on hub-only and full bootstrap runs.
- bootstrap_generate_env_vars - Normalize ``client_scope_name`` to ``groups``; merge federation LDAP settings into vault ``ldap_config``.
- bootstrap_generate_env_vars - On ocp-dev, stop pinning prod-only ``synology-nfs-csi`` when the cluster has no Synology CSI; roles now pick the cluster default StorageClass.
- bootstrap_generate_env_vars - Prefer RHBK realm over dev_hub keycloak_realm; wire keycloak hostname into dev_hub.
- bootstrap_generate_env_vars - Sanitize stale ACM operator channel release-2.14 to release-2.17.
- bootstrap_generate_env_vars - Seed vars_bookstack.yml and vars_netbox.yml with app_domain-aware defaults.
- bootstrap_generate_env_vars - Stop seeding hardcoded ``IDM_LDAP`` federation name; honor preflight ``federation_name`` (default ``LDAP``).
- bootstrap_generate_env_vars - Write devspaces hostname into ocp_devspaces_hostname.
- bootstrap_generate_env_vars - Write generate_playbook_repo_git_auth_mode into the generated aap_config_vars.yml so AAP job runs also use Bearer auth when the SCM tool is Bitbucket.
- bootstrap_generate_env_vars — map ``standalone_hostname`` to ``rhbk_hostname`` and ``install_rhbk_platform: rhel`` when RHBK standalone is selected; skip ``openshift_oidc_auth`` for standalone-only exports.
- bootstrap_generate_env_vars, netbox_oidc, bookstack, minio playbooks - Derive OIDC issuer and Keycloak realm from preflight RHBK hostname/realm (vars_rhbk.yml) instead of hardcoded prod ``rhlab`` defaults.
- bootstrap_generate_playbook_repo - Fail when Hub mode leaves vendored infra.ado in git or requirements.yml still uses type:dir; skip metadata stamp when Hub mode is on.
- bootstrap_generate_playbook_repo - GitLab playbook inherits openshift_default_storage_class for persistence.
- bootstrap_generate_playbook_repo - Include community.grafana in local vendored project requirements so Grafana datasource tasks resolve.
- bootstrap_generate_playbook_repo - Seed ``grafana_oidc`` and ``grafana_email`` playbooks so Controller job templates are not skipped when the matching playbook file is missing.
- bootstrap_generate_playbook_repo - Skip credential-store setup and use Authorization Bearer via Git http extraHeader when bootstrap_generate_playbook_repo_git_auth_mode is bearer (Bitbucket). Previously the role always wrote a git-credentials file with username:token@host which Bitbucket rejects.
- bootstrap_generate_playbook_repo - Stop listing infra.openshift_virtualization_ops and redhat.rhel_system_roles in Contoller collections/requirements.yml; they are not on public Galaxy and break project sync. Bundle them on the Contoller EE instead.
- bootstrap_resolve_component - Clear hard-coded Synology storage class default for GitLab OpenShift installs.
- bootstrap_resolve_component - Default CFK operator subscription namespace to confluent-operator-system.
- bootstrap_resolve_component - Default Grafana OIDC scopes include ``groups`` with standard ``role_map``.
- bootstrap_resolve_component - Export registry defaults when survey or extra_vars pass empty strings, not only when keys are undefined.
- bootstrap_resolve_component - Skip registry keys containing ``.`` before ``set_fact`` export (Ansible validates dynamic fact names before ``when``); fixes ``Deploy RHBK Realm`` and other JTs that only need API vars, not ``infra.ado.ocp_operatorgroups``.
- bootstrap_resolve_component - seed grafana_dev_prometheus_url before templating components_defaults, and stop referencing that play var inside the registry so non-grafana component deploys (ACM, descheduler, etc.) do not fail.
- bootstrap_resolve_component — add ``rhbk_standalone`` registry block without operator/OCP defaults.
- components_defaults / dev_hub - Install the RHDH operator Subscription into ``openshift-operators`` (reuse ``global-operators``) instead of a namespaced AllNamespaces OperatorGroup in ``rhdh``. The latter never produced an ``rhdh-operator`` CSV (Deploy Dev Hub timed out waiting for the operator).
- dev_hub - Subscribe to package ``rhdh`` on channel ``fast`` (old ``redhat-developer-hub-operator`` package is gone from the catalog).
- devspaces playbook - Print routes from openshift-devspaces app namespace.
- gitlab - Wait for CSV in ``gitlab-system`` (where Subscription installs), not empty ``gitlab`` namespace.
- gitlab OCP playbook - Install operator CR + Route (was routes-print only).
- gitlab_install - Chart 10.3.1 with lab external Postgres, Redis, and MinIO for chart 10.x (operator webhook rejects 9.x).
- gitlab_install - Configure chart 10.x registry object storage (separate S3 secret) so GitLab CR leaves Preparing/ConfigError.
- gitlab_install - Default chart version fallback ``10.3.0`` → ``9.5.0`` in the CR builder (matches components_defaults; chart 10 needs external DB).
- gitlab_install - Default chart version to ``10.3.0`` (GitLab operator v3.3 rejects ``9.7.0``; allowed: 10.3.0, 10.2.4, 10.1.6).
- gitlab_install / components_defaults - Pin OpenShift GitLab chart to ``9.5.0``. Chart ``10.x`` requires external Postgres, Redis, and object storage and left GitLab stuck in ``Preparing`` with an empty webservice.
- grafana_create_datasource - Probe Prometheus with ``/api/v1/query?query=up`` (reachable with ``cluster-monitoring-view``) instead of ``/api/v1/status/config``.
- grafana_create_datasource / grafana_install - OpenShift Grafana now defaults admin password (lab ``redhat123``) so datasource create does not assert on an empty password when UI left it blank.
- grafana_install - Always request the Keycloak ``groups`` scope and map ``groups[*]`` to Grafana roles (fixes ``IdP did not return a role attribute`` when the client scope was missing).
- grafana_install - Fix recursive Jinja loop fetching RHBK client secret; install JT no longer runs OIDC when only Deploy Grafana is selected.
- grafana_install - Fixed Jinja template error fetching RHBK client secret (replaced invalid ``.split()`` with ``regex_replace`` for realm parsing from OIDC issuer).
- grafana_install - Load ``vars_rhbk.yml`` in the Grafana deploy playbook and pass Keycloak host/realm explicitly into ``ocp_rhbk_client_secrets`` (fixes empty host/realm when ``grafana-client`` is configured in RHBK).
- grafana_install - Prefix role-local OIDC/email facts with ``grafana_install_``.
- install_aap - Fix recursive Jinja on aap_ocp_install_reset_delete_platform.
- install_aap - Prefix license/reset task facts with ``install_aap_``; replace ``ignore_errors`` with explicit ``failed_when``.
- install_dirsrv - Add missing LDIF bootstrap templates and fix aci-anon-read suffix variable.
- install_dirsrv - Break long ldap/dsconf commands and port list set_fact for ansible-lint line-length.
- install_dirsrv - Fix idempotent shell checks that used pipe ``|`` instead of ``||``, and correctly detect an existing suffix backend before create.
- install_dirsrv - Keep ldapsearch/ldapmodify shell commands on a single logical line so YAML folded more-indented newlines do not split argv (``-D: command not found`` on group membership).
- install_dirsrv - Treat suffix-backend already present or exists stdout as success on idempotent re-run.
- install_elastic - Build ECK CR definitions via set_fact to avoid YAML parse errors on integer fields.
- install_elastic - Create Elasticsearch + Kibana + Routes by default.
- install_rhbk - Default to OpenShift edge TLS (httpEnabled, no tlsSecret) so empty default-ingress PEMs no longer break Keycloak HTTPS with SSL UNEXPECTED_EOF. Validate ingress PEMs when copy mode is used; wait for cert-manager Certificate Ready when cert_manager=true.
- kafka_install - Build Kafka CR definitions via set_fact to avoid YAML parse errors on replica counts.
- kafka_install - Create Kafka CR with Route listeners by default.
- kafka_install - Default CFK external routes to ingress edge TLS (cert-manager ingress cert) instead of a self-signed CFK CA; patch operator routes after install.
- kafka_install - Emit CFK ``spec.image`` as ``{application, init}`` object (string image was rejected with 422 Unprocessable Entity).
- kafka_install - Grant CFK SA cluster Jobs RBAC (OLM ClusterRole omits ``batch/jobs`` and CrashLoops). Create ``KRaftController`` and wire ``spec.dependencies.kRaftController`` on the Kafka CR for CFK 3.x.
- kafka_install - KRaftController replicas as bare int (EE stringifies quoted Jinja).
- kafka_install - Probe confluent-operator Deployment across common operator namespaces.
- netbox_oidc - Fetch client secret via ocp_rhbk_client_secrets inside the role (same pattern as Quay/MinIO); remove duplicate playbook pre_tasks.
- netbox_oidc - Resolve issuer into netbox_oidc_issuer_resolved so survey netbox_oidc_issuer empty string cannot block asserts (extra_vars beat same-name set_fact).
- netbox_oidc - Surface Secret apply failures with readable errors; use server-side apply.
- oauth bootstrap playbook - Honor openshift_oidc_client_id from generated vars.
- ocp_acs - Auto-repair central-db password mismatch (reset DB Secret/PVC when Central CrashLoops on Postgres auth).
- ocp_acs - Default ``ocp_acs_reinstall`` to false so every run does not wipe central-db PVCs; when reinstall is on, wait for PVC deletion to finish.
- ocp_acs - Ensure ``central-pvc`` / ``central-db`` / ``central-db-backup`` PVCs exist before Central (claimName does not auto-create).
- ocp_acs - Use reencrypt Central Route with destinationCA from ``central-tls`` so browsers trust the cluster ingress / cert-manager lab cert instead of Central's self-signed passthrough certificate.
- ocp_acs / ocp_devspaces - Reduce excessive wait retries (~6 min max vs 20+).
- ocp_cert_manager - define role defaults and cert_manager_* aliases for ocp_cert_manager_* so Deploy cert-manager no longer fails on undefined ocp_cert_manager_root_ca_awspca_enabled; skip CA ClusterIssuer unless TLS material is present (IdM ACME uses its own playbook).
- ocp_component_route - Use resolved ``ocp_component_route_*`` facts in route tasks (leftover ``_route_namespace`` / ``_route_name`` caused Grafana Route JT to fail immediately).
- ocp_descheduler - Match real CSV name ``clusterkubedescheduleroperator`` (hyphenated substring never matched).
- ocp_descheduler - Set ``operator_deployment_pattern`` to ``descheduler-operator`` so CSV wait success is not followed by a Deployment name mismatch on the CSV package string.
- ocp_dev_hub - Fetch ``rhdh`` client secret via RHBK presets; fail when GitLab integration lacks token; load ``vars_rhbk.yml`` in bootstrap playbook.
- ocp_dev_hub - Fixed undefined ``ocp_dev_hub_keycloak_host`` by splitting hostname and issuer ``set_fact`` tasks.
- ocp_dev_hub - Use RHBK hostname vars; fail when OIDC client secret is missing.
- ocp_devspaces - Apply preflight hostname to CheCluster server/networking domain.
- ocp_discover_routes - Human-readable route table; OpenShift workflow ends on Print ADO Routes (always included when openshift is selected).
- ocp_htpasswd_admin - Only wait for authentication operator when OAuth was actually updated; require Available and not Degraded; longer retries.
- ocp_minio - Align Service selector with Deployment labels; wait for endpoints before exposing Routes.
- ocp_minio - Prefix role-local facts with ``ocp_minio_``; replace delete task ``ignore_errors`` with ``failed_when``.
- ocp_minio - Recreate Deployment when selector labels drift (immutable patch failure on re-run); treat empty minio_oidc_issuer as unset.
- ocp_minio - containerPort/service port as bare int (patch validation).
- ocp_oidc_auth - Prefix RHBK/OIDC resolution facts with ``ocp_oidc_auth_``.
- ocp_oidc_auth - Request only the ``groups`` extra scope for Keycloak/RHBK; strip ``openid`` (Keycloak rejects it and breaks login with ``invalid_scope``).
- ocp_operator_subscription / dev_hub - Delete stale ``redhat-developer-hub-operator-sub`` so OLM can resolve package ``rhdh``.
- ocp_operatorgroups - Fixed OperatorGroup create/reconcile tasks nested under a debug task ``when`` clause; restores valid task schema for ansible-lint.
- ocp_quay - Auto-select cluster default StorageClass when Quay storage is unset.
- ocp_quay - Bypass RHEL Postgres entrypoint ``chmod``/``chown`` that CrashLoops on Synology NFS root_squash; keep anyuid + initContainer.
- ocp_quay - Grant ``anyuid`` to default SA so Postgres (uid 26) can schedule under OpenShift restricted SCCs.
- ocp_quay - Prefix OIDC/storage resolution facts with ``ocp_quay_``; fix task key order.
- ocp_quay - Quay listens on HTTP ``8080`` in this install path: Service/Route target that port with ``edge`` TLS (not ``8443`` / reencrypt). Ensure ``pg_trgm``, ``SETUP_COMPLETE: true``, and disable ``FEATURE_ACTION_LOG_ROTATION`` unless archive storage is configured.
- ocp_quay - Treat empty ``quay_oidc_issuer_url`` as unset; require non-empty ``OIDC_SERVER`` before rendering Keycloak login config.
- ocp_rhbk_client_secrets - Prefer host vars (ocp_rhbk_realm, rhbk_realm, ocp_rhbk_hostname) over components_defaults rhlab fallback; fetch Keycloak admin password from keycloak-admin-creds when vault unset.
- ocp_rhbk_client_secrets - Treat empty-string hostname/realm vars as unset so registry defaults apply.
- ocp_wait_operator - Also match hyphen-stripped CSV names and emit clearer timeout guidance (namespace + pattern + CSVs present).
- ocp_zabbix - Apply multi-document MariaDB/Zabbix manifests with ``from_yaml_all`` so Deployment+Service templates no longer fail ``from_yaml`` at the second ``---``.
- ocp_zabbix - DB init Job loads ``create.sql.gz`` from current ubuntu server images (old ``server.sql.gz`` split is gone); delete failed Job before recreate.
- ocp_zabbix - Enable SAML SSO flag via API when RHBK is selected (Zabbix uses SAML, not OIDC, for login).
- ocp_zabbix - Treat already-changed Admin password as success during reset.
- quay playbook - Run ocp_quay (PVC/DB/Deployment/Service/Route); was OLM only.
- rhbk_client_scope - Wire ``groups`` client scope JT into RHBK workflow; attach default scope to OIDC clients (fixes Grafana missing ``groups`` claim in dev).
- rhbk_manage_federation - Resolve ``rhbk_federation_name`` from preflight ``federation_name`` instead of a fixed IdM label.
- rhbk_realm - Wait for Keycloak HTTPS ``/realms/master`` before realm API; ``validate_certs`` defaults false (lab/self-signed ingress).
- rhbk_setup_mapper - Seed IdM LDAP user-attribute mappers matching prod; honor preflight ``federation_name`` as ``rhbk_federation_name``.

Documentation Changes
---------------------

- README - Document ``infra.ado.ocp_dev_hub`` and ``infra.ado.ocp_zabbix`` in the role documentation table.
- ocp_dev_hub - Add role README (``docs/templates/role_readme_format_template.md``) required for Hub collection import.
- ocp_zabbix - Add role README (``docs/templates/role_readme_format_template.md``) required for Hub collection import.

v1.2.0
======

Major Changes
-------------

- Grafana datasources: ``Openshift-Prod`` defaults to ``thanos-querier``
  (platform + user-workload metrics). ``Openshift-Dev`` uses a remote
  Prometheus URL with ``bearer_token`` / ``bearer_token_secret``.
  ``ocp_cert_manager`` now creates ServiceMonitors with ``honorLabels``
  so certificate expiry dashboards see real Certificate namespaces.

Minor Changes
-------------

- Add OpenShift Grafana dashboards for Keycloak metrics (community 10441), K8S overview (community 15661), and cert-manager certificate expiry with main ADO cert coverage for prod and dev under ``templates/Openshift/dashboards/``.
- BookStack OIDC trusts lab CA via ConfigMap + initContainer (fixes cURL error 60).
- BookStack admin password reset and OIDC (Keycloak RHLAB) env wiring in ``bookstack_openshift``.
- Default AAP OpenShift install version is now 2.7.
- Grafana seed templates - add OpenShift Prod and Dev cluster resource overview dashboards (node CPU/memory ratios, namespace pod table, network, storage, summary stats) under ``templates/Openshift/dashboards/``.
- Grafana: deploy OpenshiftProd and OpenshiftDev folders (pinned datasources) plus
  optional shared Openshift folder with a K8S Prod/Dev dropdown
  (grafana_group_cluster_dashboards). Datasources Openshift-Prod/Dev use thanos-querier.
- Hub EE push accepts Contoller OAuth token (unused+token) for local podman without admin password.
- NetBox OIDC role + Contoller JT to wire Helm NetBox to Keycloak RHLAB.
- OpenShift Dev: document/enable cert-manager Operator + ServiceMonitors for
  Grafana expiry dashboards; Openshift-Dev datasource should use Dev
  thanos-querier (not prometheus-k8s alone) so user-workload metrics appear.
  Dev Keycloak dashboard points at Prod RHBK Micrometer metrics (shared IdP).
- Process rule: prefer ADO roles + bootstrap Contoller JTs before ad-hoc API scripts.
- RHBK manage-client bootstrap passes standard OIDC client fields from ``rhbk_clients``.
- RHBK standalone Contoller JT + playbook seed; preflight option ``standalone``.
- Release infra.ado 1.1.1 for preflight (hub-only always creates General Contoller org; Hub EE attaches Container Registry credential).
- Release infra.ado 1.1.2 for preflight overlays and collection tarball.
- ``grafana_create_datasource`` now creates a list of Prometheus datasources (default ``Openshift-Prod`` / ``Openshift-Dev``), ensures the monitoring SA token Secret, and the dashboards playbook also runs datasource + folder create. Folder/dashboard upload uses ``community.grafana`` with admin basic-auth fallback so Deploy Grafana works without a pre-made API key.
- aap_ocp_install - Accept AAP 2.7 operator channels (``stable-2.7`` / ``stable-2.7-cluster-scoped``) in addition to 2.5 and 2.6.
- aap_ocp_install - Support optional ``aap_ocp_install_rhn_subscription_id`` and service-account ``client_id``/``client_secret`` for license attach; auto-select an Ansible Automation Platform pool when subscription id is omitted.
- aap_ocp_install / bootstrap_controller - Support ``aap_ocp_install_license_only`` to skip operator install and only run ``activate_license.yml``.
- acs_report - New role to generate RHACS vulnerability reports from Central workload export (``raw`` / ``rhsource`` / ``age`` / ``all``), with ``--all`` / ``--rhsre`` / ``--sev`` / ``--component`` scope options and companion summary JSON.
- acs_report - Ship a Grafana posture dashboard with Red Hat-source and raw component bar charts, unique CVE / Critical / Important totals, daily discovery inflow, and cumulative backlog growth.
- acs_report - Ship sample Grafana dashboard ``files/grafana/rhacs-vulnerability-overview.json`` seeded from scrubbed prod Critical+Important+Fixable component counts.
- ado-preflight-ui - Add AAP 2.7 to the version selector and pass it through to bootstrap.
- ado-preflight-ui - Checking Hub collection publish, Push EE, or Run Hub updates only also enables Galaxy/registry credential setup so org + pull auth are ready for Contoller.
- ado-preflight-ui - Test AAP connection (controller ping) before bootstrap
  ansible when configuring an existing Contoller.
- bookstack_openshift - New role to deploy BookStack + MariaDB on OpenShift (PVC, Route, Contoller JT).
- bootstrap - Add AWS platform umbrella selection via preflight
  ``components``, ``component_apps.aws``, and ``component_options.aws``.
  ``ec2_ami_copy`` remains the first app with shared ``vault_aws.yml`` and
  ``vars_aws.yml`` credentials. Legacy standalone ``ec2_ami_copy`` preflight
  selection remains supported.
- bootstrap - Add ``ado-copy-ami-bootstrap`` playbook, job template, and
  ``vars_ec2_ami_copy`` generation for ``infra.ado.ec2_ami_copy`` cross-region
  AMI copies.
- bootstrap - Add shared ``vault_aws.yml`` / ``vars_aws.yml`` credentials for
  all AWS bootstrap consumers (``ec2_ami_copy``, cert-manager AWS PCA, and
  future modules).
- bootstrap - Seed playbook ``playbooks/acs/ado-acs-report.yml`` and Controller JT ``ADO | ACS RHACS Vulnerability Report``.
- bootstrap_controller - Accept ``aap_version: 27`` and use the AAP 2.5+ gateway apply path.
- bootstrap_controller - Add RHACS report job templates (survey, rhsource, raw, age) and ``ADO | ACS RHACS Report Workflow`` when the ``acs_report`` option is selected.
- bootstrap_controller - Add ``ADO | IdM Manage AD Trust`` job template for ``idm_ad_trust_install``.
- bootstrap_controller - Add ``ADO | Satellite Keycloak OIDC`` job template for ``satellite_oidc``.
- bootstrap_generate_env_vars - Allow Patching to reuse an existing AAP inventory via ``component_config.patching.inventory_mode: existing`` and ``inventory_name`` instead of creating ``<org>-RHEL-Inventory``.
- bootstrap_generate_env_vars - Also imply the ``compliance`` component from ``component_options.rhel`` the same way ``stig`` is implied.
- bootstrap_generate_env_vars - Expand ACS ``component_options`` into playbook/JT selectors (same pattern as Satellite/IdM).
- bootstrap_generate_env_vars - Honor Galaxy credential ``order`` (1 = first in org Galaxy search list); emit optional non-admin Contoller user from Galaxy tab.
- bootstrap_generate_env_vars - Honor ``pre_installs.install_aap`` and map component ``replicas`` (including AAP controller replicas) from preflight form values.
- bootstrap_generate_env_vars - Honor preflight AAP version ``2.7`` / ``27`` for generated ``aap_version``, operator channel, and EE image.
- bootstrap_generate_env_vars - Honor preflight ``component_config.aap.operator_scope`` (``all_namespaces`` or ``namespaced``) when choosing the AAP operator channel; explicit ``operator_channel`` still wins.
- bootstrap_generate_env_vars - Overlay IdM AD trust vars/vault secrets from preflight and create IdM inventory when AD Trust is selected.
- bootstrap_generate_env_vars - Stage a selected RHBK standalone zip into
  ``files/`` and set ``rhbk_standalone_zip`` to the playbook-relative path
  so AAP can copy it from the controller/EE.
- bootstrap_generate_env_vars - When preflight Galaxy setup is enabled, emit Galaxy/Hub API Token and Container Registry credentials (and org ``galaxy_credentials`` attach) using General Contoller admin/OAuth fallbacks when tokens are empty — same pattern as Hub EE push.
- bootstrap_generate_env_vars / preflight - Pass hostname, vaulted RHN password, optional subscription id, and admin credentials through to license activation.
- bootstrap_generate_playbook_repo - AD trust bootstrap playbook loads ``vars_idm.yml``/``vault_idm.yml`` and targets the IdM inventory.
- bootstrap_generate_playbook_repo - Add Satellite Keycloak OIDC bootstrap playbook.
- bootstrap_generate_playbook_repo - Added ``community.grafana`` and ``grafana.grafana`` to generated collection requirements.
- bootstrap_generate_playbook_repo - Default generated ``collections/requirements.yml`` pin for ``infra.ado`` is ``1.0.3``.
- bootstrap_generate_playbook_repo - Seed Grafana dashboard templates under
  ``playbook_repo_seed/templates/`` for copy-out: Openshift ``*.json.j2``
  dashboards and the RHACS vulnerability overview sample
  (``templates/RHACS/dashboards/rhacs-vulnerability-overview.json``).
- bootstrap_generate_playbook_repo / bootstrap_controller - Wire BookStack playbook and JT seed; selectable as ``bookstack`` OpenShift app.
- bootstrap_resolve_component - Register ``bookstack`` component defaults.
- bootstrap_resolve_component / preflight - Default ``grafana_folders`` now points at ``templates/Openshift`` and ``templates/RHACS``.
- capsule_install - Added RHSM subscription tasks to register Capsule hosts with Satellite and enable required repositories.
- capsule_install - Added ``capsule_install_setup_insights`` (default ``false``) to control Insights setup during Capsule registration.
- capsule_install - Added skeleton role structure for Red Hat Satellite Capsule installation.
- capsule_install - Updated role defaults and main task flow to support preliminary check and RHSM registration.
- ci - Start fakecloud in the Molecule pipeline for scenarios listed in
  ``extensions/molecule/fakecloud_scenarios.txt`` so AWS API integration
  tests (``integration_ec2_ami_copy`` and
  ``integration_ec2_ami_copy_keep_name`` for ``infra.ado.ec2_ami_copy``)
  run without real cloud credentials.
- collections - Declare ``redhat.rhel_idm`` in collection requirements and playbook repo seed/template so IdM server/client/replica jobs can install the certified collection from Automation Hub.
- docs - Expanded Hub recovery/permanence runbook for shared-Postgres LWLock failures.
- idm_ad_trust - Replaced ``ipa`` CLI / ``ansible.builtin`` shell wrappers with ``redhat.rhel_idm`` modules (``ipatrust``, ``ipadnsforwardzone``, ``ipaidrange``, ``ipagroup``, ``ipasudorule``). Service start/restart (smb, named, sssd) now uses ``infra.ado.rhel_services_management``. OS-level steps (packages, firewalld, crypto policy, ``ipa-adtrust-install``) remain builtin where no collection role exists.
- infra.ado - Preflight/bootstrap support for Grafana multi-folder git sources (json vs json.j2), alerts upload, ACS policies-from-git, RHBK multi-client + LDAP federation/mapper wiring, AAP license manifest/RHN activation, banner survey fields, and htpasswd add/replace/remove.
- infra.ado.ec2_ami_copy - Added ``integration_ec2_ami_copy_keep_name``
  Molecule scenario to exercise copies that omit ``name``.
- infra.ado.ec2_ami_copy - ``name`` is optional; omit it to reuse the source
  AMI name, or set it to rename the copied AMI in the destination region.
- infra.ado.idm_ad_trust - New role and playbook to establish two-way IdM/AD trust, DNS forward zone, ID range fixes, and AD external group mapping for SSH/sudo.
- infra.ado.idm_ad_trust - Run ``ipa-adtrust-install``, ensure SMB, open ``freeipa-trust`` firewall, disable DNSSEC validation for AD forward zones, re-kinit after AD trust install, and support one-way or two-way trusts.
- infra.ado.idm_ad_trust - Update default AD forest targets to ``ad.lab`` / ``adwindows.ad.lab`` / ``192.168.0.61``.
- infra.ado.ocp_aap_hub_harden - New role to pin Hub to single replicas, single gunicorn workers, and install maintenance CronJob against core_apiappstatus LWLock storms.
- infra.ado.ocp_aap_hub_harden - Pin Hub to dedicated unmanaged Postgres secret and vacuum ``core_apiappstatus`` on ``aap-hub-dedicated-postgres-0`` instead of shared Controller Postgres.
- infra.ado.ocp_devspaces - Configurable disable of getting-started samples, default workspace image/devfile URL, and dashboard image overrides (CLI/preflight).
- infra.ado.rhbk_client - Run Keycloak API tasks with ``connection: local`` so
  client create works when the play targets a remote Satellite host.
- infra.ado.satellite_oidc - Create Keycloak client ``ado-satellite`` in realm ``rhlab`` with ``infra.ado.rhbk_client``, fetch the client secret, enable Foreman Keycloak on Satellite, and apply OIDC login-delegation settings.
- install_gitlab / install_grafana — standalone RHEL Omnibus GitLab CE/EE and Grafana roles with Contoller bootstrap playbooks and job templates (``ado-install-*-standalone-bootstrap``), airgap RPM path/url vars, and gitlab_standalone / grafana_standalone component wiring.
- install_gitlab / preflight - Optional ``tls.crt`` / ``tls.key`` PEMs and
  optional RHN org + activation key for standalone URL installs. GitLab
  playbook waits for SSH and pings the host before gathering facts.
- install_rhbk — optional standalone HTTPS on port 8443 using the same tls_crt/tls_key PEM pattern as the OpenShift RHBK path (install_rhbk_standalone_https_enabled).
- preflight - ACS form option to deploy RHACS vulnerability report job templates and workflow.
- preflight - Add a visible ``Attach AAP license`` card on Install / Run (manifest or RHN list+attach), including license-only attach for an existing AAP without reinstalling the operator.
- preflight UI - Core Environment and Pre-installs are top-level tabs; Agent install-config lives under Pre-installs only.
- satellite / idm - Default component options are empty; Satellite dynamic inventory is an explicit selectable option.

Removed Features (previously deprecated)
----------------------------------------

- infra.ado.vpn_access - Removed from the collection; lab VPN / IdM user provisioning lives outside ADO under lab-tools (Add user to lab).

Bugfixes
--------

- AAP license attach now posts ``subscriptions_client_id`` /
  ``subscriptions_username`` field names expected by Controller
  ``/config/subscriptions/`` (bare ``client_id`` / ``username`` caused
  ``Missing subscription credentials`` on AAP 2.5+). Portal-style
  values in client ID (e.g. ``rh-ee-*``) are remapped to username/password.
- Clarify AAP license RHN attach failures for ``Missing subscription credentials`` (AAP 2.5+ service account client_id/client_secret) and send the subscriptions POST body as a proper JSON object.
- Grafana OpenShift dashboards: remove broken ``origin_prometheus`` filters from
  K8S views (caused systemic No data on OCP), replace Keycloak SPI dashboards
  with RHBK Micrometer metrics (``jvm_*`` / ``http_server_*``), and make
  cert-manager expiry tiles show 0 instead of No data for empty windows.
- Prefer General-tab AAP hostname and admin password for license-only attach instead of stale Install AAP ``component_config.aap.hostname`` values, and surface RHN subscription-list HTTP errors without dumping secrets.
- aap_ocp_install - Detect an existing cluster-scoped AAP operator and skip creating another OperatorGroup/Subscription so a second namespace does not cause InterOperatorGroupOwnerConflict or break the original install.
- aap_ocp_install - Fail when the requested AAP version differs from an existing cluster-scoped operator instead of installing a second operator.
- aap_ocp_install - Prefer the operator-discovered controller/platform route host for RHN license attach instead of only the preflight hostname hint.
- aap_ocp_install - RHN license activation now lists subscriptions and POSTs ``/config/attach/`` with a ``subscription_id`` instead of only posting username/password to ``/config/`` (which left new AAP installs on the subscription wizard).
- aap_ocp_install_upstream - On AAP 2.5+ unified installs, Hub no longer gets a dedicated ``*-hub`` Route (API is on the platform gateway). Stop failing the install waiting for that missing route; fall back to the gateway URL for Hub readiness checks so license activation can run.
- acs_report - Use ``#!/usr/bin/env bash`` on ``rhacs-report.sh`` (mode 0644
  in git). ansible-test allows that shebang on non-module files and
  shellcheck needs one; the role copies the script to ``/tmp`` as 0755.
- ado-preflight-ui - Remove playbook-adjacent vendored ``infra.ado`` before bootstrap so Ansible cannot shadow the staged collection tarball.
- ado-preflight-ui - Restore Logs/Events search, fix DevSpaces config crash when defaults are missing, and replace Pre-installs with Install AAP / OpenShift agent checkbox cards.
- bookstack_openshift - Use ``mariadb-admin`` probes, port 8080, PVC initContainer/subPaths, and integer Service/Deployment fields for Contoller EE.
- bootstrap_controller - After project apply, set ``scm_url`` / ``scm_branch``
  on existing Contoller projects so a new git branch is used before sync.
- bootstrap_controller - Always create Contoller organizations on hub-update-only runs, and ensure the General organization exists even when generated configs list a different org.
- bootstrap_controller - Clarify Hub collection IndexError warning as "version already present" and point operators at Force update or galaxy.yml bump.
- bootstrap_controller - Contoller project create no longer sets ``update_project: true`` (sync-on-create), which failed during ``install_collections`` when Hub lacked ``infra.ado``. Projects are created first, then synced with actionable Hub guidance on failure.
- bootstrap_controller - Contoller project sync failure guidance no longer implies Hub republish is required; Hub update remains optional when ``infra.ado`` is already present.
- bootstrap_controller - Contoller project sync failures now fail with guidance to publish ``infra.ado`` to AAP Hub when ``collections/requirements.yml`` cannot be satisfied.
- bootstrap_controller - Do not create RHEL Compliance/STIG job templates from a Patching-only selection. Selecting ``rhel`` now only maps the patch-host job template; compliance and STIG require those components (or RHEL options) explicitly.
- bootstrap_controller - Do not create an org-scoped ``Ansible Galaxy``
  credential. AAP ships that name as a platform-global credential; attach it
  to the organization instead of failing with already-exists.
- bootstrap_controller - Filter Satellite/IdM job templates and workflows by option keys (for example ``satellite_client_tools``, ``idm_client_tools``) instead of the coarse ``satellite``/``idm`` components.
- bootstrap_controller - Hub EE push no longer hard-fails hub-update-only runs when the preflight/Dev Spaces host has no podman/docker; skips with guidance (optional skopeo path when pull-from-remote is enabled).
- bootstrap_controller - Install AAP during bootstrap when ``install_aap`` is set, without requiring the AAP platform component or Using AAP / Contoller API fields.
- bootstrap_controller - On hub-update-only runs, apply Galaxy/Hub API Token credentials and org attach before ``meta: end_host`` so Hub + Galaxy (or either alone) both work when selected.
- bootstrap_controller - On hub-update-only runs, reload ``aap_config_vars.yml`` before applying Galaxy/Hub credentials so stale ``configs/controller`` does not skip credential create/attach when Galaxy setup is enabled.
- bootstrap_controller - Prefer generated ``controller_bootstrap_environment_choices`` over the old fixed survey list.
- bootstrap_controller - Resolve AAP install flags when preflight omits ``component_config.aap`` or ``pre_installs.aap`` (single-component bootstrap tests).
- bootstrap_controller - Resolve OpenShift API host/token with empty-string defaults so Install AAP can build a kubeconfig when ``token`` is blank in another vars file.
- bootstrap_controller - Skip create/update when an execution environment
  already exists (or GET returns 403). Org tokens can use a global EE on
  job templates but cannot PATCH it; bootstrap continues with projects and
  JTs.
- bootstrap_controller - Skip generating AAP job templates when their playbook was not generated into the project, preventing ``Playbook not found for project`` failures.
- bootstrap_controller - fix license-only AAP attach failing with recursive template loop when ``include_role`` vars defaulted ``aap_ocp_install_platform`` onto itself (license-only skips the platform set_fact).
- bootstrap_controller / push_hub_ee - Create Contoller Container Registry credential from General admin/token and attach it to the Contoller EE so Hub image pulls no longer ImagePullBackOff with invalid username/password.
- bootstrap_controller / push_hub_ee - Split Hub EE org/cred ``set_fact`` so Contoller org resolve no longer fails with ``bootstrap_controller_hub_ee_org is undefined`` (same-task self-reference).
- bootstrap_controller push_hub_ee - Lowercase Hub EE repository names for registry API compatibility (``ADO-ee`` → ``ado-ee``) and surface skopeo stderr on push failure instead of a censored ``no_log`` failure.
- bootstrap_generate_env_vars - Always create ``<org>-RHEL-Inventory`` when the Patching group is selected, and accept managed hosts from ``component_config.patching`` as well as ``component_config.rhel``.
- bootstrap_generate_env_vars - Create Satellite/IdM server inventories only when server/capsule/replica install options are selected.
- bootstrap_generate_env_vars - Emit survey ``environment_choices`` from the primary preflight environment plus optional ``additional_environments`` (no hardcoded ``dev/test/preprod/prod`` list when generating from preflight).
- bootstrap_generate_env_vars - Empty Satellite/IdM option lists no longer expand to all install playbooks/JTs.
- bootstrap_generate_env_vars - Expand Satellite and IdM ``component_options`` into playbook/JT selectors so client-only selections no longer copy every Satellite/IdM bootstrap playbook and job template.
- bootstrap_generate_env_vars - Generate ``ipaclient_*`` and ``ipaadmin_password`` mappings in IdM vars/vault so client-only bootstrap can join hosts without DNS autodiscovery.
- bootstrap_generate_env_vars - Generate ``vars_aap.yml`` for Install AAP even when AAP is not a selected component, and skip Contoller API access for that install-only run.
- bootstrap_generate_env_vars - Treat ``idm`` under ``component_apps.patching`` as IdM selected so ``<org>-IDM-Inventory`` is generated for patching-only runs.
- bootstrap_generate_env_vars - Write ``rhel_sat_reg_*`` and ``satellite_activation_key`` from preflight ``component_config.satellite.activation_key`` (client host registration) instead of reusing the RHN activation key.
- bootstrap_generate_env_vars - Write shared ``vault_aws.yml`` credentials without overwriting them when processing the ``aws`` component overlay.
- bootstrap_generate_env_vars / bootstrap_controller - license-only and ``attach_aap_license`` preflight runs synthesize ``component_config.aap`` and treat attach as install-during-bootstrap so attach no longer skips with empty ``component_config``.
- bootstrap_generate_playbook_repo - Generated ``collections/requirements.yml`` no longer pins ``infra.ado``; Contoller/Hub installs latest unless an explicit version override is set.
- bootstrap_generate_playbook_repo - IdM manage-client playbook now loads ``vars_idm.yml``/``vault_idm.yml``, maps bootstrap IdM settings to ``redhat.rhel_idm.ipaclient`` inputs, and runs with ``become``.
- bootstrap_generate_playbook_repo - Target RHEL/IdM client playbooks at ``hosts: all`` so they run against the dedicated RHEL inventory without requiring a missing ``rhel_servers``/``ipaclients`` group.
- bootstrap_generate_playbook_repo - When Hub collection update is not requested, omit ``collections/requirements.yml`` (so Contoller project sync does not call Galaxy/Hub) and vendor ``infra.ado`` into the git project for job runtime.
- bootstrap_generate_playbook_repo - vendor ``infra.ado`` with ``rsync`` excludes (``.ansible/``, ``.git/``, etc.) so license-only bootstrap does not hang on a full ``ansible.builtin.copy`` of the collection tree.
- capsule_install - Aligned defaults and argument specs with preliminary check variable names.
- ci - Install ``boto3`` and ``botocore`` in Molecule jobs that start fakecloud.
- ci - Keep ``.local`` pip installs and XDG/ansible-lint ``.cache`` out of
  the collection work tree (gitignore, galaxy ``build_ignore``, lint
  excludes). Collection CI helpers under ``scripts/`` stay as Python
  (not Ansible).
- ci - Make ``ansible-lint --offline`` match GitHub CI by mocking
  Automation Hub and community modules that cannot load in the runner,
  wrapping long YAML lines, skipping empty-spec ``args[module]``
  warnings, replacing the IdM AD-trust ``include_role`` handler, and
  fixing ``var-naming`` / ``no-handler`` findings that failed the
  Ansible Lint job.
- ci - Remove committed ``infra-ado-*.tar.gz`` collection build artifacts that caused unit-galaxy ``ade install`` to fail when multiple tarballs were present in the repository.
- ci - Skip tox-ansible ``py3.14`` / ``py3.14-milestone`` sanity entries.
  ansible-test compile treats Python 3.14 ``SyntaxWarning`` as an error for
  ``return`` in a ``finally`` block inside site-packages ``impacket``, which
  is not collection code.
- ci - Stop requiring ``redhat.rhel_idm`` in collection-root ``collections/requirements.yml`` so GitHub Actions Galaxy installs succeed. ``redhat.rhel_idm`` remains in generated playbook-repo requirements for Automation Hub environments.
- grafana_upload_dashboards - Drop ``#!/usr/bin/env python3`` from
  ``adapt-dashboard-for-folder.py``. The task already runs it with
  ``python3``, so a collection shebang is not required.
- infra.ado - Relax ``requires_ansible`` to ``>=2.15.0`` for preflight UI bootstrap hosts.
- infra.ado.bootstrap_controller - Treat ``ansible.hub.ah_collection`` approve ``IndexError`` as non-fatal so Hub publish does not stop bootstrap when force-update is enabled.
- infra.ado.bootstrap_generate_env_vars - Always write ``infra_config_vars.yml`` with shared OpenShift ``host``/``token``/``verify_ssl`` so component playbooks can set ``K8S_AUTH_*``.
- infra.ado.bootstrap_generate_playbook_repo - Prefer ``/workspace/collections`` over vendored ``./collections`` and remove shadowed ``infra.ado`` copies from the generated project.
- infra.ado.bootstrap_generate_playbook_repo - Resolve ``group_vars`` via ``playbook_dir`` and default ``K8S_AUTH_HOST`` from ``api_host`` when ``host`` is unset.
- infra.ado.bootstrap_resolve_component - Added ``acm`` defaults and banner/ACS var aliases; Grafana email/folders stubs.
- infra.ado.bootstrap_resolve_component - Skip dotted registry keys when exporting facts so components with legacy ``infra.ado.*`` entries no longer fail Ansible var naming.
- infra.ado.idm_ad_trust - Detect existing trusts case-insensitively so ``trust-add`` is not retried after a successful establish.
- install_gitlab - Enforce root password with ``gitlab-rails`` after install; ``gitlab.rb`` ``initial_root_password`` only applies on first Omnibus bootstrap, which left Contoller survey passwords (e.g. redhat123) out of sync on re-runs.
- ocp_virtualization - Default instance type ``u1.large`` (8Gi) to avoid ``ErrorUnschedulable`` from ``u1.xlarge`` memory pressure on busy lab workers.
- rhel_sat_reg - Fall back to ``satellite_config_*`` / vault Satellite credentials when ``rhel_sat_reg_*`` is unset, and assert required registration inputs before calling the Satellite API.
- satellite_install - Added missing documented default variables for admin password, reinstall control, and DNS inputs.
- satellite_install - Restart crond instead of chronyd during RHSM subscription tasks.
- satellite_oidc - Accept Keycloak access-token audience ``account`` in
  addition to the client id. Foreman validates the access token, and RHBK
  sets ``aud`` to ``account`` (client id is ``azp``), which caused SSO to
  fail after a successful Keycloak login.
- satellite_oidc - Use Apache ``OIDCResponseType code`` (authorization code)
  instead of ``id_token``. The Keycloak client has implicit flow disabled, so
  the implicit callback POST to ``/users/extlogin/redirect_uri`` returned HTTP 400.

Documentation Changes
---------------------

- Keep republishing ``infra.ado`` as ``1.0.3`` when forcing Hub updates unless a version bump is explicitly requested.
- README - Linked ``infra.ado.idm_ad_trust`` in the collection role index.
- bookstack_openshift / ocp_virtualization - Expand role READMEs for Contoller, images, and scheduling.
- bootstrap_controller - Documented ``ADO | IdM Manage AD Trust`` job template generation for ``idm_ad_trust_install``.
- bootstrap_generate_env_vars - Document migration from legacy
  ``ocp_awspca_*`` vault keys in ``vault_openshift.yml`` /
  ``vault_cert_manager.yml`` to shared ``vault_aws.yml`` plus awspca
  bootstrap playbook remap.
- bootstrap_generate_env_vars - Documented preflight ``additional_environments`` survey choices and IdM AD trust var/vault overlays.
- capsule_install - Added required Role Molecule Testing section to README format verification.
- capsule_install - Aligned ``meta/argument_specs.yml`` with role defaults, including renamed ``capsule_install_*`` options.
- capsule_install - Documented ``capsule_install_selinux_state`` (default ``enforcing``) in the README and argument specs.
- capsule_install - Documented preliminary check validation, grubby/IPv6/SELinux behavior, and reboot handler.
- capsule_install - Removed stale task/template file listings from README role structure and task overview.
- capsule_install - Replaced placeholder argument specs with options aligned to capsule_install defaults.
- capsule_install - Updated README for preliminary check, RHSM subscribe flow, role variables, and role structure.
- capsule_install - Updated README for rhsm_subscribe task flow, renamed defaults, and current role structure.
- capsule_install - Updated README to reflect the current skeleton role and align documented variables with defaults.
- ci - Document fakecloud-backed Molecule testing in
  ``extensions/molecule/FAKECLOUD.md``.
- docs - Document dedicated Hub Postgres as the permanent fix for shared-DB LWLock storms.
- infra.ado.acs_upload_policies - Added template-compliant role README required by galaxy-importer build-import checks.
- infra.ado.ec2_ami_copy - Document optional ``name`` in module examples and
  collection README module index entries.
- infra.ado.grafana_upload_alerts - Added template-compliant role README required by galaxy-importer build-import checks.
- infra.ado.idm_ad_trust - Documented lab defaults, AD DNS forwarder prerequisite, one-way vs two-way trust, and client SSSD checklist in the role README.
- infra.ado.idm_ad_trust - Reformatted role README to match ``docs/templates/role_readme_format_template.md``.
- infra.ado.ocp_aap_hub_harden - Reformatted role README to match the ADO role README template required by CI.
- infra.ado.vpn_access - Added template-compliant role README with usage example and variables table.
- install_gitlab / install_grafana - New standalone RHEL Omnibus GitLab and Grafana roles with Contoller JT/playbook seeds (see ``install_gitlab_grafana`` fragment).
- ocp_awspca - Document bootstrap ``vault_aws.yml`` credential path and
  legacy PCA vault migration for existing environments.
- satellite_install - Updated README task overview and role structure to match current files.

v1.1.0
======

Minor Changes
-------------

- infra.ado.ec2_ami_copy - Added module to copy an AWS AMI between regions with wait, encryption, optional source-tag copy, and tag-based idempotency.

Breaking Changes / Porting Guide
--------------------------------

- Dropped Ansible 2.16 support (EOL). ``meta/runtime.yml`` ``requires_ansible`` is now ``>=2.17.0``, matching CI and the ``amazon.aws`` dependency.

Bugfixes
--------

- ci - Install ``galaxy.yml`` collection dependencies before ``antsibull-changelog release`` so modules that extend external doc fragments (for example ``amazon.aws``) can be parsed during release builds.
- ci - Install the local collection with ``--no-deps`` in Molecule jobs so ``galaxy.yml`` runtime dependencies are not resolved from Galaxy during role scenario runs.
- ci - Skip Ansible 2.16 and ``py3.12-milestone`` tox-ansible sanity/unit matrix entries; ``amazon.aws`` requires Ansible ``>=2.17`` and current ansible-core milestone requires Python ``>=3.13``.
- infra.ado.ec2_ami_copy - Declare ``amazon.aws`` as a collection dependency and fix module documentation metadata so ansible-test validate-modules passes.

Documentation Changes
---------------------

- README - Added collection purpose overview and a complete role index with one-line descriptions and links to each role README.
- README - Documented modules alongside roles; detailed module usage lives under ``docs/modules/``.
- README / docs - Ansible version compatibility updated to ``>=2.17.0``.

New Modules
-----------

- infra.automation_development_office.ec2_ami_copy - Copy an AMI between AWS regions.

v1.0.2
======

Minor Changes
-------------

- Bootstrap can materialize OpenShift auth from an uploaded kubeconfig
  (or host+token), then optionally install Admin HTPasswd and NFS CSI
  storage in the preflight pod before AAP install.
- OpenShift Virt network defaults - drop preflight static IP seeding; add optional ip_range guidance for the survey help text while keeping gateway, DNS, and prefix_length as optional survey defaults.
- Wire the ``iscsi_csi`` OpenShift option to ``ocp_iscsi_storage``
  (bundled Synology CSI manifests via kubernetes.core, client-info
  secret from DSM credentials, StorageClass, optional snapshotter)
  with bootstrap prep, playbook, and job template support.
- Wire the ``nfs_csi`` OpenShift option to ``ocp_nfs_storage`` (Helm
  csi-driver-nfs 4.11.0, privileged SCC RoleBindings, StorageClass)
  with playbook and job template support.
- aap_ocp_install - add an ADO wrapper around the vendored infra.aap_utilities 3.5.0 aap_ocp_install role for AAP 2.5 and 2.6 operator/platform deployments on OpenShift.
- bootstrap AAP on OpenShift install - add component_config.aap.minimal_footprint to disable Hub, EDA, and Lightspeed for CPU-constrained clusters (Controller + Gateway only).
- bootstrap AAP on OpenShift install - support component_config.aap.admin_username / admin_password (vault: aap_admin_password). Bootstrap creates the ``{instance}-admin-password`` Secret and sets ``spec.admin_password_secret`` on the AnsibleAutomationPlatform CR.
- bootstrap roles - generate native aap_ocp_install variables and a single AAP-on-OpenShift playbook/job template instead of the incomplete copied AAP 2.4 placeholders.
- bootstrap_controller / preflight - add component_config.aap.install_during_bootstrap. When true, bootstrap writes install vars, runs infra.ado.aap_ocp_install in the preflight pod, and skips playbook/AAP config generation, Controller connectivity/smoke/apply, and the Install AAP job template. Rerun bootstrap once AAP is up to configure the Controller. When false (default), selecting the OpenShift aap app still generates that job template and OpenShift workflow node for later use.
- bootstrap_generate_env_vars - write Satellite manifest uploads as satellite_config_manifest_file (with derived src/path and upload flag) for the Satellite configure playbook.
- bootstrap_generate_env_vars / OpenShift Virt - accept optional preflight static_ip, prefix_length, gateway, and dns_servers values, write them to generated vars (including openshift_virt_network_defaults), and seed the Provision OpenShift Virt VM survey defaults from those values.
- bootstrap_generate_env_vars / bootstrap_controller - configure AAP 2.5+ Automation Gateway authenticators from preflight aap.auth (Keycloak OIDC, LDAP, Keycloak SAML). Writes vault_gateway_auth.yml and applies gateway_authenticators / gateway_authenticator_maps through infra.aap_configuration.dispatch during bootstrap.
- bootstrap_generate_env_vars / satellite_config - emit and default satellite_config_rhn_connected to true; UI/CLI preflight can override with component_config.satellite.rhn_connected.
- bootstrap_generate_playbook_repo - include kubernetes.core and redhat.openshift in generated project collection requirements.

Bugfixes
--------

- CI collections/requirements.yml - drop redhat.openshift. It is not published on public Galaxy (Automation Hub only), which broke ansible-galaxy install in GitHub Actions. Token-auth OpenShift paths use kubernetes.core; username/password login still needs redhat.openshift from Automation Hub at runtime.
- aap_ocp_install, aap_ocp_install_upstream, ocp_iscsi_storage - align role README headings with the collection README format template so README verification passes.
- aap_ocp_install_upstream - do not resolve redhat.openshift.openshift_auth when an OpenShift API token is already provided. Username/password login and token revoke live in separate task files so token-auth installs work with only kubernetes.core (as used by preflight bootstrap).
- bootstrap_controller - fix OpenShift Virt VM survey apply failure where provision_openshift_virt_prefix_length default was emitted as the string "24" instead of integer 24 (quoted placeholder substitution order).
- bootstrap_controller - normalize string and dictionary AAP labels before creating them so generated organization labels do not fail AAP 2.5+ bootstrap runs.
- bootstrap_generate_env_vars / OpenShift Virt playbook - inherit OpenShift skip_tls_verify (and API host/token when blank) for VM provisioning, and fall back to generated OpenShift TLS vars so the job no longer fails when provision_openshift_virt_skip_tls_verify is unset.
- bootstrap_generate_playbook_repo - configure generated AAP projects to sync on launch and wait for project creation so job runs pick up current collection requirements from the generated repository.
- bootstrap_generate_playbook_repo - generate infra.ado collection requirements with only the collection name and version so AAP resolves the source through its configured content repositories.
- bootstrap_resolve_component - normalize app_domain from the generated apps_domain value (or derive apps.<domain> for legacy vars) before rendering component defaults, and register openshift_virt so VM provisioning no longer fails during common variable resolution.
- ci - remove unsupported ``user`` platform key from ``integration_rhel_patching`` and ``integration_rhel_repos_default`` Molecule configs so podman driver schema validation passes.
- ocp_iscsi_storage - wrap multi-document CSI manifests as Kubernetes List resources and clear executable bits so ansible-test yamllint and shebang sanity checks pass.

v1.0.1
======

Minor Changes
-------------

- Add OpenShift Virtualization VM launch survey options for image preference, instance type, custom CPU and memory, disk size, static networking, password setup, and optional root SSH.
- Add Satellite install sizing, storage mount, deployment version, RHN organization, location, admin password, and activation key defaults to the bootstrap env var generator so UI and CLI preflight runs can populate the Satellite install role.
- Add default Satellite install tuning tiers and storage mount definitions to the Satellite install role.
- Add optional OpenShift Virtualization VM provisioning to bootstrap generation, including component vars, generated playbook repo content, and an AAP job template for CLI and UI preflight runs.
- Limit OpenShift Virtualization preflight-derived values to the OpenShift API endpoint, API token, TLS verification setting, and SSH public key so VM sizing and guest customization are controlled from the AAP launch survey.
- bootstrap_controller - Publishes the generated infra.ado collection to AAP Hub on AAP 2.5+ runs when the Hub publish option is enabled.
- bootstrap_controller - Stops after the AAP Hub publish step when the collection-only update flag is enabled.
- bootstrap_generate_env_vars - Added a collection-only Hub update flag so callers can update infra.ado in AAP Hub without generating component bootstrap content.
- bootstrap_generate_env_vars - Added a generated force-update toggle for publishing the bundled infra.ado collection to validated content in AAP Hub.
- collection - Fill out galaxy metadata with ADO project links, tags, and runtime collection dependencies.
- collection - Standardize the collection and role Ansible requirement metadata on ansible-core 2.16.
- roles - Flatten task entrypoints that only imported a single task file.

Bugfixes
--------

- Apply generated AAP inventory sources directly with ansible.controller so Satellite dynamic inventory sources are created when enabled from either the UI preflight JSON or CLI variables.
- Generated env var YAML now suppresses YAML anchors and preserves machine credential SSH private keys with a trailing newline instead of extra spaces.
- Keep Automation Hub and optional runtime collections out of galaxy.yml hard dependencies so installing the built infra.ado artifact does not fail when public Galaxy cannot resolve Red Hat or local-only collections.
- Normalize generated AAP survey choices so list values remain separate options instead of collapsing into a single dropdown entry.
- Remove remaining install-time galaxy.yml dependency resolution so pod and offline installs of infra.ado use container-provided collection tarballs.
- Satellite RHN organization IDs and activation keys are written as vault-backed values, with activation keys preserved when supplied by the UI.
- Satellite bootstrap playbooks now load generated env vars from the project root when running under AAP and enable become where host changes require it.
- Satellite install VG name is now generated from preflight/CLI input and raw installer-only fields are no longer duplicated under generic component config.
- Satellite install role defaults and task references now consistently use `satellite_install_rhn_*`, `satellite_install_size*`, `satellite_install_min_*`, and other non-duplicated install variable names.
- Satellite storage install variables now use the names consumed by the storage tasks, including `satellite_install_vg_name`, `satellite_install_req_dirs`, and `satellite_install_data_*`.
- Stop silently removing checked Satellite dynamic inventory sources during AAP credential-type preflight unless the compatibility skip flag is explicitly enabled.
- bootstrap_controller - Corrects AAP controller auth preflight messages to reference the generated aap_vault.yml file.
- bootstrap_controller - Loads generated AAP config variables and enables the AAP apply path for collection-only Hub update runs so the Hub publish step is not skipped.
- bootstrap_controller - Passes the generated AAP Hub repository target when publishing infra.ado so collection updates land in validated content instead of the published repository.
- bootstrap_controller - Stops waiting indefinitely on AAP Hub collection import processing after the upload is submitted so UI runs can return the final recap.
- bootstrap_generate_env_vars - Handles empty component and platform lists when running in AAP Hub collection-only update mode.
- bootstrap_generate_env_vars - Treats an empty Satellite deployment version as missing and writes the default 6.19 value.
- bootstrap_generate_env_vars - point the generated AAP execution environment at the supported AAP 2.6 RHEL 9 execution environment image instead of the generic AWX EE image so Satellite inventory syncs can load redhat.satellite.foreman.
- bootstrap_generate_env_vars - render the Satellite TLS validation setting into dynamic inventory source vars so AAP Satellite inventory syncs honor the UI and CLI skip TLS setting.
- bootstrap_generate_playbook_repo - Generates project collection requirements with an infra.ado version pin and AAP Hub source URL so AAP project syncs install the collection version containing newly generated roles such as ocp_virtualization.
- satellite_config - Defaults the Satellite deployment version to 6.19 for repository label generation.
- satellite_install - Defaults the Satellite deployment version to 6.19 so installs do not fail preliminary validation when generated vars omit the version.

v1.0.0
======

Minor Changes
-------------

- Add RHEL patching survey prompts for reboot behavior, package selection, package state, exclusions, disabled repositories, cache refresh, kernel cleanup, and skip-broken handling.
- Add Satellite service account inputs to generated environment vars so Satellite configuration can connect using UI or CLI-provided credentials.
- Add optional Satellite 6 dynamic inventory source generation for AAP, including a Satellite credential and inventory source settings for UI and CLI preflight runs.
- Added ACM bootstrap playbook and job template coverage so selected ACM components produce AAP content.
- Added OpenShift htpasswd, console banner, and cert-manager configuration variables for generated UI and CLI preflight runs.
- Added an OpenShift bootstrap workflow that includes selected admin htpasswd, cert-manager, console banner, RHBK, Grafana, GitLab, Pega, Kafka, AAP, ECK, GitOps, 389ds, OADP, Quay, ACS, and ACM job templates when those templates are generated.
- Bootstrap generation now removes playbook, environment variable, vault, and AAP job template artifacts for components that are no longer selected.
- Check AAP controller API connectivity before applying bootstrap controller objects and run a configurable demo job template smoke test.
- Correct the Satellite registration job template survey definition to use survey_spec and the standard bootstrap controller variables.
- Normalize RHEL patching list inputs so AAP survey text answers can be used as package, exclude, and disabled repository lists.
- Sync generated bootstrap playbook repositories with the remote branch before pushing so repeated UI or CLI generation runs can rebase on origin first.
- aap_build_ee - Added optional ``aap_build_ee_ansible_core`` and ``aap_build_ee_ansible_runner`` variables for minimal base image builds.
- aap_build_ee - Normalized ``aap_build_ee_collections`` input to support dict, list, and flat object formats when rendering ``requirements.yml``.
- aap_build_ee - Updated ``aap_build_ee_collections`` to accept a mapping of collection name to version constraint for generated ``requirements.yml``.
- ado-preflight-ui - Add Satellite field help, consistent skip-TLS wording, IDM configuration controls, immediate SSH key paste support, and an end-of-run ADO bootstrap recap.
- bootstrap_controller - add an AAP job template for RHEL STIG hardening with surveys for environment, compliance profile, and STIG profile.
- bootstrap_controller - attach the organization label to generated AAP job templates and workflow templates so each bootstrap run has an org-based top-level filter label in addition to component labels.
- bootstrap_controller - prefix generated job and workflow template names with the configured AAP organization.
- bootstrap_controller - verify the organization label exists in AAP after label creation so missing domain/filter labels fail visibly during bootstrap.
- bootstrap_generate_env_vars - Added generated AAP Machine credential support for RHEL, Satellite, and patching workflows, including ``vault_machine_cred.yml`` for SSH key material.
- bootstrap_generate_env_vars - Prefer component app selections over stale selected_component_apps values when importing older preflight JSON files.
- bootstrap_generate_env_vars - Preserve UI and CLI IDM configuration fields for DNS, replica, certificate, custom certificate, and auto-forwarder settings while removing the obsolete IDM storage value.
- bootstrap_generate_env_vars - add AAP additional credential inputs, org-based AAP object naming, and hub collection toggle vars for UI and CLI preflight flows.
- bootstrap_generate_env_vars - allow UI and CLI preflight JSON RHEL STIG options to generate the STIG component artifacts and profile vars.
- bootstrap_generate_env_vars - map OpenShift LDAP, OAuth/RHBK, route discovery, and pull secret checkboxes to distinct component app keys so UI and CLI payloads can select them independently.
- bootstrap_generate_playbook_repo - add a RHEL STIG hardening bootstrap playbook and optional generated repository STIG requirements for ``redhat.rhel_system_roles`` without making it a hard dependency of ``infra.ado`` installation.
- ci - Add changelog preview for dev pre-releases, including release notes and a downloadable ``CHANGELOG-preview.rst`` asset built from accumulated fragments.
- ci - Added ADO collection roles to ``mock_roles`` and excluded generated bootstrap seed payloads from source lint checks.
- ci - Added automatic collection build and GitHub Release asset attachment for dev tag pre-releases and published releases. Ansible Galaxy publish is now manual via the Release infra.ado workflow_dispatch job.
- ci - Generate ``CHANGELOG.rst`` from accumulated changelog fragments automatically when a GitHub Release is published, commit the result to ``main``, and include the changelog in the release collection tarball.
- docs - Add a role documentation index to the collection README with links to each role README.
- ocp_console_banner - accept add/update/delete state aliases while keeping present/new/absent compatibility.
- rhel_ext_system_roles - add support for invoking the upstream STIG RHEL system role through the existing wrapper.
- rhel_repos - Added Podman Molecule integration scenario on UBI 8 and UBI 9.
- satellite_config - Added a condition so third-party products and repositories are created on Satellite only when satellite_products is defined and non-empty.
- satellite_config - Added a condition to create third-party products and repositories on Satellite only when satellite_products is defined and non-empty.
- satellite_config - Added condition to create 3rd party products and repositories on Satellite only when satellite_products is defined and non-empty.

Breaking Changes / Porting Guide
--------------------------------

- rhel_repos - Renamed role from ``platform_repos``; use ``infra.ado.rhel_repos`` and ``rhel_repos_*`` variables instead of ``platform_repos_*``.

Removed Features (previously deprecated)
----------------------------------------

- platform_ec2 - Removed role.

Bugfixes
--------

- Add generated RHEL compliance and Satellite install/config/content-view playbooks and job templates, plus RHEL and Satellite workflow templates that target the matching generated component inventories.
- Attach the plain organization label to generated job templates and workflows so AAP domain/filter views can show the organization grouping.
- Create an organization label/domain such as ADO and keep generated job-template and workflow labels organization-prefixed.
- Generate both a focused patching workflow and a full RHEL workflow with simplified workflow nodes so AAP creates workflow templates reliably.
- Generate component-specific AAP inventories so the default inventory contains only localhost, RHEL managed hosts use the RHEL inventory, IDM hosts use the IDM inventory, and Satellite server jobs use the Satellite server inventory.
- Generate workflow template labels as top-level label lists instead of related label strings so infra.aap_configuration can create workflow templates without failing on missing label object names.
- Ignore stale component app selections from inactive groups so an OpenShift run with old RHEL/Satellite JSON state does not enable Satellite dynamic inventory or require Satellite service account fields.
- Keep optional OpenShift configuration jobs, such as Console Banner and Admin HTPasswd, as independent workflow start branches so they are added to AAP workflows even when other optional OpenShift jobs are not selected.
- Load OpenShift htpasswd and console banner jobs from vars_openshift and vault_openshift so selected OpenShift runs do not depend on ungenerated vars_htpasswd or vars_common files.
- Load generated AAP and component vault files before rendering controller config files so Satellite dynamic inventory credentials can reference generated vault variables.
- Map generated workflow config files to the controller_workflows dispatcher variable so AAP workflow templates are applied, not only written to Git.
- Normalize additional AAP credential names and Satellite dynamic inventory object names to the organization-prefixed naming pattern.
- Normalize generated AAP project names to the organization-prefixed naming pattern so UI and CLI inputs such as test-project become RH-test-project when the organization is RH.
- Normalize generated primary AAP Vault and Machine credential names to the organization-prefixed naming pattern so UI and CLI inputs such as test-vault and test-machine become RH-test-vault and RH-test-machine when the organization is RH.
- Normalize generated primary AAP inventory names to the organization-prefixed naming pattern so inputs such as test-inventory become RH-test-inventory when the organization is RH.
- Preflight the optional Satellite 6 dynamic inventory credential type before applying AAP credentials, and skip only the Satellite inventory source when that credential type is unavailable.
- Preserve vault variable references in generated controller credential config files instead of resolving secrets during config generation.
- Prune generated workflow nodes that reference unselected job templates so partial OpenShift app selections do not create invalid AAP workflows.
- Refresh generated AAP config and vault files on preflight JSON runs so UI reruns do not keep stale controller object definitions.
- Reload generated controller config files before applying AAP objects so split inventories, hosts, inventory sources, labels, job templates, and workflow templates are created from the current UI or CLI run.
- Render additional AAP credentials with credential-type-specific inputs, so Vault credentials use vault_password instead of machine credential fields.
- Render generated Console Banner survey choices as AAP-compatible newline-separated options so the default update action is accepted and OpenShift workflow creation is not blocked during AAP dispatch.
- Restore generated vault file encryption for preflight/UI runs and allow noninteractive CLI runs to provide a vault password file.
- Skip the post-AAP-config Git push when only AAP configs are generated and no playbook repository was generated.
- Stop adding the Satellite TLS verification flag to Satellite credential inputs because AAP credential schemas may not accept it as a credential field.
- Treat Satellite dynamic inventory as enabled when older preflight JSON selects Satellite but omits the dynamic inventory setting.
- aap_build_ee - Fixed ``ansible_core`` and ``ansible_runner`` rendering to use ansible-builder 3.x ``package_pip`` object schema.
- bootstrap_controller - Continue bootstrap runs when the optional smoke-test job template is missing after AAP connectivity succeeds.
- bootstrap_controller - Report safe AAP connectivity failure details instead of stopping on a fully censored no_log result, and persist the UI or CLI TLS validation setting into generated AAP vars.
- bootstrap_controller - Use the AAP 2.5 and 2.6 controller gateway API path for connectivity and smoke-test checks while keeping the AAP 2.4 controller API path.
- bootstrap_controller - include the UI or CLI supplied environment name in generated AAP job and workflow template survey choices and use it as the default environment.
- bootstrap_controller - include the console banner job template in generated OpenShift workflows and expose add/update/delete survey choices for banner management.
- bootstrap_controller - only generate optional OpenShift and RHBK AAP job templates when their matching options are selected, preventing unchecked resources from being created in AAP.
- bootstrap_generate_env_vars - gate OpenShift HTPasswd admin and console banner values behind `component_options.openshift` entries so UI and CLI preflight runs only generate those optional settings when selected.
- bootstrap_generate_env_vars - infer OpenShift console banner and HTPasswd option apps from submitted option values as a fallback for older UI payloads that omitted `component_options`.
- bootstrap_generate_env_vars - prefer modern `components` and `component_apps` preflight fields over the legacy `selected_component_apps` list so OpenShift option changes are not collapsed to a selected child app such as RHBK.
- bootstrap_generate_playbook_repo - Fixed generated bootstrap seed playbook YAML indentation and malformed ``vars_files`` entries so generated playbooks pass syntax and lint checks.
- bootstrap_generate_playbook_repo - Fixed generated bootstrap seed playbooks to reference real role names for ``include_role`` tasks.
- bootstrap_generate_playbook_repo - generate an OpenShift-scoped console banner playbook when the OpenShift console banner option is selected so UI and CLI runs create the workflow job target under `playbooks/openshift`.
- bootstrap_generate_playbook_repo - only copy optional OpenShift LDAP, OAuth/RHBK, route discovery, pull secret, and RHBK realm/client/IDP/ federation playbooks when their matching options are selected.
- ci - Ensure changelog fragments are only consumed and deleted when an official GitHub Release is published. Dev tag pushes and pre-releases now use preview-only changelog generation with a post-run verification that repository fragments are unchanged.
- ci - Fix changelog PR creation after releases by removing the generated-only guard, staging fragment deletions correctly, and improving PR branch handling.
- ci - Fix changelog generation to use ``antsibull-changelog release --version``, render ``CHANGELOG.rst`` from fragments, and set GitHub Release notes from the compiled changelog instead of auto-generated commit summaries.
- ci - Install mikefarah/yq in collection build jobs instead of the Ubuntu ``yq`` package, which does not support ``yq -i`` for updating ``galaxy.yml`` version on tag builds.
- ci - Move Ansible Galaxy publish to a separate manual-only workflow so GitHub Release events no longer trigger automatic Galaxy publication from ``main``.
- ci - Remove the non-compliant shebang from ``scripts/validate_release_version.py`` so ansible-test sanity shebang checks pass.
- ci - Stop overwriting ``galaxy.yml`` namespace during tag builds so release tarballs are built as ``infra.ado`` instead of ``ado.ado``.
- ci - Stop syncing ``.github/actions`` from ``main`` during release jobs so tag builds use the pipeline from the checked-out branch or tag ref.
- ci - Sync ``.github/actions`` from ``main`` during release jobs so tags use the current changelog tooling, validate release versions for antsibull-changelog compatibility, and fail early on invalid tags such as ``249.0.0.1-rc1``.
- ci - Use fully qualified ``refs/heads/`` refspec when pushing changelog release branches from detached HEAD checkouts in Actions.
- ocp_operatorgroups - Fixed task imports to reference existing ``create_operatorgroup.yml`` and ``delete_operatorgroup.yml`` task files.

Documentation Changes
---------------------

- Align bootstrap playbook examples with role README basic usage examples.
- CODE_OF_CONDUCT - Added repository Code of Conduct with Ansible Community CoC adoption and ADO addendum.
- bootstrap_resolve_component - Replaced a smart quote in the role README so Ansible sanity ``no-smart-quotes`` passes.
- ci - Expanded ``.github/README.md`` into a full developer and maintainer guide covering all GitHub Actions workflows, PR requirements, Molecule testing, local validation, collection builds, dev pre-releases, official releases, and troubleshooting.
- kafka_install - Restored the README environment authentication section required by the role's Molecule verify scenario.
- roles - Normalized role README files to match the repository role README format template and replaced generated placeholder text with role-specific summaries, variables, usage, and test notes.
