# IEEE 802.11ah / IEC 61850 GOOSE conformance audit

Audit date: 2026-12-20  
Audited scenario: `IEEE-802.11ah-ns-3/scratch/iec61850-goose-edca.cc` and the locally patched imec-idlab/ns-3.23 Wi-Fi module.

## Executive verdict

The simulator can be described accurately as an **IEEE 802.11ah-only, pure-EDCA simulation of a protocol-faithful GOOSE latency model with optional periodic SV and PTP traffic abstractions**. It cannot currently be described as a wire-compatible or conformant IEC 61850-8-1/9-2 implementation.

| Audit item | Verdict | Evidence and qualification |
|---|---:|---|
| Only IEEE 802.11ah network devices are instantiated | **Pass** | `WifiHelper::SetStandard(WIFI_PHY_STANDARD_80211ah)` is used at line 1042; every AP/STA device is installed by that helper. No CSMA, point-to-point, LTE, WAVE, WiMAX, 6LoWPAN, bridge, TAP, or other network helper occurs in the scenario. |
| No cable, other radio, conventional WLAN, or IP stack | **Pass** | The application installs only `PacketSocketHelper` at lines 1083--1086. No `InternetStackHelper`, IPv4, IPv6, ARP, UDP, or TCP is installed. The AP relays traffic over the same 802.11ah BSS, so both sensor--AP and AP--actuator transmissions are HaLow radio transmissions. |
| 868 MHz, 2 MHz, fixed requested modes | **Pass (configuration)** | The source configures 2 MHz, 802.11ah, `OfdmRate7_8MbpsBW2MHz`, and `OfdmRate650KbpsBW2MHz` around lines 1033--1045; line 1078 sets every installed PHY to 868 MHz. This confirms simulator configuration, not regulatory certification or RF-hardware conformance. |
| Pure EDCA, QoS voice access category, zero RAW | **Pass** | QoS is enabled on STAs/AP; `NRawStations=0`, `SlotNum=0`, and `PageSlicingActivated=false` appear at lines 1064--1066. Every GOOSE packet receives the profile's TID (6 by default) at line 653. The local `StaWifiMac` patch keeps zero-RAW STAs awake (`m_pureEdcaAlwaysAwake`). |
| Complete IEEE 802.11ah standard conformance | **Not guaranteed** | The target is an old research fork based on ns-3.23. Source inspection proves which model is selected; it cannot establish complete implementation coverage, certification, or interoperability with commercial HaLow equipment. |
| Direct, connectionless Layer-2 publisher/subscriber behavior | **Partial pass** | Packet sockets avoid TCP/IP and use protocol value `0x88B8`. This resembles GOOSE's connectionless link-layer behavior, but the standardized IEC 61850-8-1 mapping is to ISO/IEC 8802-3 frames, not directly to IEEE 802.11ah MAC frames. |
| IEC 61850 GOOSE protocol identifier | **Partial pass** | The reusable profile declares `0x88B8`, which publisher/subscriber packet sockets use. In this model, however, `WifiNetDevice::Send()` places that value in an LLC/SNAP header. It is not an Ethernet II GOOSE frame with the standardized fixed GOOSE header. |
| Standard GOOSE destination addressing | **Fail** | Line 549 sends to `ff:ff:ff:ff:ff:ff`. IEC 61850 GOOSE uses configured multicast addresses in the recommended `01-0C-CD-01-00-00`--`01-0C-CD-01-01-FF` range. The source comments acknowledge that the legacy AP does not forward arbitrary GOOSE multicast addresses. |
| Standard fixed GOOSE header | **Fail** | The model has no APPID, Length, Reserved1, or Reserved2 fields. Its private 16-byte state header contains numeric flow ID, `stNum`, `sqNum`, and TAL. Measurement timestamps and event classification are now zero-airtime ns-3 packet tags rather than PDU bytes. |
| ASN.1/BER `IECGoosePdu` | **Fail** | Lines 83--88 explicitly say the complete ASN.1/BER PDU is not encoded. Missing protocol fields include textual `gocbRef`, `datSet`, `goID`, IEC timestamp `t`, `test`, `confRev`, `ndsCom`, `numDatSetEntries`, and BER-encoded `allData`. Payload bytes merely pad the configured frame size. |
| SCL, GoCB, data set and data attributes | **Fail** | There is no IEC 61850-6 SCL configuration, `GSEControl`, configured data set, APPID/MAC association, configuration revision, typed data values, quality, or source timestamp. A numeric sensor/actuator pair identifier is not a GoCB reference. |
| `stNum`/`sqNum` and retransmission concept | **Partial pass** | A physical event increments `stNum`, resets `sqNum`, publishes after the configured IED processing delay, and retransmits with increasing intervals. This is a protocol-faithful latency abstraction, but it is not sufficient to make the message a standards-decodable GOOSE PDU. |
| TAL and subscriber state processing | **Partial pass** | TAL now describes the actual next publication interval. The subscriber expires stale state and rejects duplicate/out-of-order `stNum`/`sqNum` values. Complete conformance still requires `confRev`, `ndsCom`, `test`, data-set decoding, and the normative edge cases associated with those fields. |
| IEC priority/VLAN semantics | **Experimental Wi-Fi mapping** | GOOSE uses TID 6, while optional SV and PTP TIDs are configurable. These values select IEEE 802.11 EDCA access categories; they are not IEEE 802.1Q VLAN headers or PCP fields. No VLAN or Ethernet-switch model is present. |
| IEC 62351 GOOSE security | **Not implemented / study scope** | No authentication, signature, key management, or IEC 62351-6/9 function is modeled. If the claimed scope includes secured GOOSE, this is a conformance failure; otherwise it must be stated as an excluded feature. |
| IEC/UCA conformance guarantee | **Fail** | There are no UCA conformance tests, standards-decodable packet captures, independent certification, or interoperability tests against a real IED/library. |

## Network-layer audit

The scenario does not instantiate a wired segment. The sensors, actuators, and AP each receive a `WifiNetDevice` created under `WIFI_PHY_STANDARD_80211ah`. A sensor transmission reaches the AP over HaLow and the AP forwards the group frame over HaLow to the stations. The names `WifiHelper`, `WifiNetDevice`, `ApWifiMac`, and `StaWifiMac` are ns-3 class names shared by the fork; they do not add an 802.11a/b/g/n/ac network.

`WifiNetDevice::Send()` adds an `LlcSnapHeader` and sets its Type field to the packet-socket protocol number (`src/wifi/model/wifi-net-device.cc`, lines 277--285). At reception it removes that header and passes the Type to the upper callback (lines 319--342). Consequently, the simulation carries `0x88B8` as an LLC/SNAP protocol identifier across an 802.11ah data service. It does **not** construct an ISO/IEC 8802-3 Ethernet frame.

IEC 61850-8-1 defines the specific communication service mapping for MMS and ISO/IEC 8802-3 frames. Therefore, the two requirements “strict IEC 61850-8-1 GOOSE mapping” and “only direct IEEE 802.11ah, with no Ethernet adaptation/bridge” cannot both be claimed as standardized behavior. The present all-wireless transport is a valid research hypothesis, but its direct GOOSE-over-HaLow encapsulation must be identified as experimental.

The audited source rebuilt successfully. Waf reported that the target was built with only the ns-3 `core`, `mobility`, `network`, `propagation`, `stats`, and `wifi` modules. `ldd` confirmed the executable links only those six ns-3 shared libraries; in particular, no ns-3 `internet`, `csma`, `point-to-point`, LTE, or other network-technology module is linked. A six-second smoke run also printed the expected 868 MHz/2 MHz, AC_VO, RAW-disabled, and TIM-sleep-disabled configuration.

## GOOSE state-machine audit

The publisher correctly captures several traffic characteristics useful for latency experiments:

- idle publications occur every `T0` while `stNum` remains unchanged and `sqNum` increases;
- the GUI identifies `T1` as IEC MinTime and `T0` as IEC MaxTime, and exposes
  the exact number of publishers triggered by each coincident event;
- the general timing defaults follow the ABB SSC600 documented values of
  4 ms MinTime and 10,000 ms MaxTime; scenario presets may override them;
- an event cancels the pending timer, increments `stNum`, resets `sqNum`, records the physical-event timestamp, and publishes immediately;
- repetitions keep the same state number and increase the sequence number;
- a lost primary copy may be recovered by a repetition, and latency is measured from event onset to the first accepted copy.

These behaviors approximate GOOSE retransmission traffic, but the interval list is a study parameter rather than proof of protocol conformance. `eventStartNs`, `txTimeNs`, and the event-kind value are now carried in `LatencyTraceTag`, outside the PDU, and therefore do not consume radio bytes. The numeric flow ID remains private simulation state.

The receiver performs logical flow filtering, TAL expiry, strict state/sequence progression, configurable subscriber processing delay, and first-delivery accounting. It is still not a complete GOOSE subscriber because it cannot validate configuration revision, process `ndsCom`/`test`, decode a data set, or expose IEC quality and timestamp semantics.

## Optional SV and PTP workload scope

The simulator can add periodic Sampled Values and PTP publisher/subscriber flows to the same HaLow BSS. Their frame size, period or rate, pair count (SV), and IEEE 802.11 TID are configurable. A compact private flow/sequence header and zero-airtime trace tag support logical filtering and per-frame response-time measurement. These applications reproduce offered load and contention timing; they do not encode standards-decodable IEC 61850-9-2 Sampled Values or implement PTP clock synchronization. All first periodic frames are released at the same post-association instant for critical-instant experiments. There is no Ethernet device, switch queue, VLAN, bridge, or wired fallback.

## Required remediation before a stronger claim

1. Implement the eight-byte GOOSE fixed header: APPID, Length, Reserved1, and Reserved2, with range/length validation.
2. Implement BER encoding/decoding of `IECGoosePdu`, including `gocbRef`, TAL, `datSet`, `goID`, `t`, `stNum`, `sqNum`, `test`, `confRev`, `ndsCom`, `numDatSetEntries`, and typed `allData` values.
3. Represent real GoCB and data-set configuration, preferably imported from or checked against IEC 61850-6 SCL, rather than treating a pair number as the GoCB reference.
4. Use configured GOOSE multicast addresses and APPIDs. The legacy HaLow AP must first be corrected and tested so it forwards the relevant IEEE group addresses.
5. Extend the subscriber from its current TAL/state/sequence checks to `confRev`, `test`, `ndsCom`, data-set and normative edge-case processing if protocol interoperability becomes a study objective.
6. Define and publish the experimental encapsulation/adaptation profile from ISO/IEC 8802-3 GOOSE semantics to IEEE 802.11ah, including how VLAN PCP/user priority maps to 802.11 TID/AC. This can make the experiment reproducible; it does not turn the mapping into IEC 61850-8-1 conformance.
7. Produce packet captures that Wireshark decodes as GOOSE, add malformed/boundary test vectors, and run relevant UCA subscriber/publisher procedures. Interoperability testing against an independent IEC 61850 library or IED is also required before any interoperability claim.
8. If secured GOOSE is in scope, add the relevant IEC 62351-6 mechanisms and IEC 62351-9 key-management assumptions and tests.

## Consequences for the existing results and paper

The latency results remain measurements of the implemented HaLow EDCA traffic model: packet size, IED processing parameters, event timing, retransmission schedule, optional periodic SV/PTP offered load, TAL/state/sequence behavior, AP forwarding, contention, per-frame response time, and first-copy recovery are represented. They are **not** evidence that a standards-conformant IEC 61850 wire stack meets the TT deadlines. The manuscript should disclose the compact headers and experimental direct wireless mapping.

## Standards evidence used

- IEC 61850-8-1 states that its SCSM maps services to MMS and ISO/IEC 8802-3 frames: <https://webstore.iec.ch/en/publication/6021>.
- IEC 61850-7-2 defines the abstract communication services, including publisher/subscriber fast and reliable event distribution: <https://webstore.iec.ch/en/publication/6015>.
- IEC 61850-6 defines SCL for IED and communication-system configuration: <https://webstore.iec.ch/en/publication/6013>.
- UCA's IEC 61850-8-1 server test procedures exercise the GOOSE multicast range, reserved fields, VLAN variants, `ndsCom`, and encoding behavior: <https://redmine.ucaiug.org/attachments/download/3254/UCAITestProcedureServer61850-8-1Ed2Amd1_Rev1p3%28Released%29.pdf>.
- A public technical description of the Ethernet/GOOSE fixed header and BER PDU fields is available here: <https://www.fit.vut.cz/research/publication-file/11832/TR-61850.pdf>.

## Scope of the guarantee

This source audit guarantees only that the audited scenario creates no non-802.11ah network path and installs no IP transport stack. It cannot guarantee complete IEEE 802.11ah conformance of the legacy simulator or IEC 61850 GOOSE/SV conformance. The listed wire-format and service-model deviations demonstrate that the traffic applications are non-conformant abstractions intended for wireless performance studies.
