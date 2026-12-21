# IEC 61850 GOOSE over IEEE 802.11ah: pure-EDCA scenario

The project adds [`scratch/iec61850-goose-edca.cc`](scratch/iec61850-goose-edca.cc),
a protocol-faithful GOOSE latency experiment over IEEE 802.11ah. It intentionally
installs no Internet stack and creates no IPv4, UDP, or TCP endpoints.
Publishers and subscribers use `PacketSocket` with protocol value `0x88B8`.
The model reproduces the GOOSE state, retransmission, validity, group-delivery,
priority and frame-size behavior that affects latency; it does not claim a
wire-compatible ASN.1/BER IEC 61850-8-1 PDU or standardized direct HaLow SCSM.

## Simulated scenarios

All scenarios use one IEEE 802.11ah AP and a configurable number of
sensor--actuator pairs (`nPairs`, 10 by default). Sensor *i* publishes to
actuator *i*. The stations are fixed at random
positions in a disc of configurable radius `rho` (100 m by default), with the
AP at the centre. Both sensor-to-AP and AP-to-actuator transmissions use only
the IEEE 802.11ah HaLow radio channel. There is no cable, conventional WLAN,
second radio technology, or mixed-network segment. The old fork does not
forward arbitrary IEC multicast addresses, so frames use the HaLow
all-stations address and each actuator filters the custom `goCbRefId` field.

Names such as `WifiHelper`, `WifiNetDevice`, and the ns-3 `wifi` module are
legacy simulator API names. Every installed device in this scenario is set to
`WIFI_PHY_STANDARD_80211ah`; those class names do not add another technology.

The MAC configuration is contention-only EDCA:

- RAW is absent. The AP advertises an empty RPS with zero RAW stations and zero
  RAW slots; the patched legacy MAC treats this as unrestricted EDCA.
- TIM page slicing and station sleep are disabled. Every station remains awake.
- QoS is enabled at the AP and STAs. A `QosTag(6)` maps every GOOSE frame to
  `AC_VO` / `VO_EdcaTxopN`.
- The PHY uses 868 MHz, a 2 MHz channel, fixed MCS 8
  (`OfdmRate7_8MbpsBW2MHz`) for data, and
  `OfdmRate650KbpsBW2MHz` for control frames.

Three traffic conditions run together after a five-second association warm-up:

1. **Steady state.** Each sensor publishes a heartbeat every `T0` (1000 ms).
   The state number remains fixed and the sequence number increases.
2. **Independent events.** Each sensor draws its next physical event interval
   uniformly between 300 and 600 s. An event increments `stNum`, resets
   `sqNum` to zero, and produces a primary frame after the configured publisher
   processing delay (zero by default). Retransmissions follow 2, 4, 8, 16, ...
   ms intervals until the schedule returns to `T0`.
3. **Coincident bursts.** A separate 300--600 s uniform timer selects two to
   five different sensors and triggers them at the same simulation instant.
   This produces correlated `AC_VO` contention while leaving RAW disabled.

The compact 16-byte `GooseApduHeader` stores only the logical flow identifier,
`stNum`, `sqNum`, and `timeAllowedToLive`. Physical-event time, MAC enqueue time,
and event classification are ns-3 packet tags: they consume no simulated radio
bytes and do not distort airtime. TAL is derived from the actual next publication
interval. Each subscriber rejects duplicate/out-of-order state and sequence
numbers and expires state according to TAL. The first valid copy for
`(pairId, stNum)` completes the event; `sqNum > 0` means that a retransmission
recovered a lost primary copy.

### Extensible IED and traffic organization

[`scratch/iec61850-traffic-model.h`](scratch/iec61850-traffic-model.h) separates
the reusable model from the topology:

- `TrafficProfile` defines the IEC 61850 message family, PacketSocket protocol,
  MSDU size, 802.11 user priority, and publisher/subscriber processing delays.
- `IedPairConfig` binds a logical flow to its publisher and subscriber nodes and
  HaLow devices. Adding IED pairs is data-driven; the main program builds a
  vector of these records and `GooseIedInstaller` installs the applications.
- `LatencyTraceTag` carries instrumentation outside the simulated PDU.
- `TrafficProfile::SampledValues(...)` already defines the reusable SV profile
  metadata and protocol value `0x88BA`. Adding SV requires a periodic
  `SampledValuesPublisher`/subscriber and installer consuming the same
  `IedPairConfig`; the HaLow topology and measurement-tag infrastructure do not
  need to be rewritten.

`--nPairs` remains the simplest way to add identical GOOSE publisher/subscriber
pairs. Heterogeneous IEDs can be added by appending configurations with different
profiles, sizes, priorities, and processing delays before the installation loop.

## Build and run

This ns-3 fork requires Python 2 for waf. A project-local Python 2.7.18 build is
stored in `../toolchains/src/Python-2.7.18/python.exe` for WSL2. From Ubuntu:

```bash
cd "/mnt/c/Users/lange/OneDrive/UFSC/Simulacoes Fernando/IEEE-802.11ah-ns-3"
CXXFLAGS="-std=c++11 -Wno-error" \
  ../toolchains/src/Python-2.7.18/python.exe ./waf configure \
  --disable-examples --disable-tests --disable-python \
  --enable-modules=core,network,mobility,propagation,wifi
CXXFLAGS="-std=c++11 -Wno-error" \
  ../toolchains/src/Python-2.7.18/python.exe ./waf build
../toolchains/src/Python-2.7.18/python.exe ./waf --run \
  "iec61850-goose-edca --simTime=3600 --csvOut=goose_edca_latency_results.csv"
```

Supported options are `--simTime`, `--gooseSize`, `--T0`, `--T1`,
`--BeaconInterval`, `--rho`, `--seed`, `--nPairs`, `--csvOut`, and
`--ttCsvOut`, plus `--publisherProcessingMs` and `--subscriberProcessingMs`.
The default processing delays are zero for continuity with the existing
network-focused campaign. Use `--PrintHelp` for the generated ns-3 option
summary.

The event CSV records physical-event onset, MAC enqueue, network reception,
application delivery, publisher processing, HaLow network delay, subscriber
processing, retransmission wait, and total modeled transfer time. Every delivered
event is directly auditable as publisher processing + retransmission wait +
network delay + subscriber processing. The TT CSV reports
cumulative IEC 61850 transfer-time
compliance at 3, 10, 20, 100, 500, and 1000 ms (TT6 through TT1). The event
CSV also contains one Boolean flag for every TT6--TT1 deadline plus the TT0
late-delivery bin, so every class can be plotted directly. An event that is
never delivered fails every deadline. A publisher IED complies with a class
only when all its observed events meet that class. TT0 is exported only as a
descriptive late-delivery bin (`>1000 ms`), not as a compliant class.

The multi-size campaign retained in `results/tt_campaign/final/` uses 5, 10,
20, and 40 publisher pairs (10, 20, 40, and 80 communicating IED endpoints),
seeds 1--3, 650 s per run, pure EDCA, and no RAW. Its pooled summary is in
`tt_campaign_summary.csv`. Reproduce the 12 runs from WSL with:

```bash
bash run_tt_campaign.sh
```

After correcting the legacy pure-EDCA sleep callback, the campaign delivered
100% of events for 10, 20, and 40 communicating IEDs and 99.23% for 80 IEDs.
Median latency was approximately 8.6 ms; pooled maxima were 201.85, 143.79,
139.45, and 185.47 ms. Event-level and publisher-level compliance summaries
are retained as `tt_class_plot_data.csv` and
`tt_ied_compliance_summary.csv`. The two audit controls are in
`../audit_controls.csv`.

## Legacy-fork compatibility changes

The imec-idlab code assumed that every S1G beacon contained at least one RAW
assignment and that TIM sleep was active. Local changes make an empty RPS a
valid pure-EDCA configuration, initialize old beacon fields deterministically,
keep all EDCA queues enabled when no RAW exists, and keep stations awake when
page slicing is off. The station queue callback explicitly bypasses power-save
transitions in this mode, and the unrestricted state is preserved after each
beacon. Unconditional diagnostic prints were also demoted to debug logging.
These changes do not schedule a RAW interval.

---

If you use our work, you can use the following citation to refer to it:
> Le Tian, Amina Sljivo, Serena Santi, Eli De Poorter, Jeroen Hoebeke, Jeroen Famaey. **Extension of the IEEE 802.11ah NS-3 Simulation Module.** Workshop on ns-3 (WNS3), 2018.

You can find the paper on [ResearchGate](https://www.researchgate.net/publication/324910418_Extension_of_the_IEEE_80211ah_ns-3_Simulation_Module).

### IEEE 802.11ah ns-3 
> alpha version

This repository hosts an implementation of the IEEE802.11ah (Wi-Fi HaLow) protocol for the NS-3 network simulator. It comes pre-packaged with NS-3 version 3.23 but multiple modules are updated to the 3.25 version to incorporate congestion control fixes for TCP traffic.

This module includes support for:
* Restricted Access Window (RAW) with interface for dynamic configuration
* Traffic Indication Map (TIM) segmentation 
* Energy consumption model
* Adaptive Modulation and Coding Scheme (MCS)

### Installation and usage instructions ###
* Clone the project from git
* Follow the instructions on https://www.nsnam.org/wiki/Installation to prepare all dependencies. For Ubuntu, those are:
```
sudo apt-get update
sudo apt-get -y install gcc g++ python
sudo apt-get -y install gcc g++ python python-dev
sudo apt-get -y install qt4-dev-tools libqt4-dev
sudo apt-get -y install mercurial
sudo apt-get -y install bzr
sudo apt-get -y install cmake libc6-dev libc6-dev-i386 g++-multilib
sudo apt-get -y install gdb valgrind
sudo apt-get -y install gsl-bin libgsl2 libgsl2:i386
sudo apt-get -y install flex bison libfl-dev
sudo apt-get -y install tcpdump
sudo apt-get -y install sqlite sqlite3 libsqlite3-dev
sudo apt-get -y install libxml2 libxml2-dev
sudo apt-get -y install libgtk2.0-0 libgtk2.0-dev
sudo apt-get -y install vtun lxc
sudo apt -y install git
git clone https://github.com/imec-idlab/IEEE-802.11ah-ns-3.git
```
* Change into IEEE-802.11ah-ns-3 directory.  
* Configure waf:
`CXXFLAGS="-std=c++11" ./waf configure --disable-examples --disable-tests`
* Build:
`./waf`
* Run the simulation (if you use [ahVisualizer](https://github.com/imec-idlab/ahVisualizer) start it first):
`./waf --run test`
    * Pass the arguments for desired setup e.g.:
    
    `./waf --run "test --seed=1 --simulationTime=60 --payloadSize=256"`
  
  
### RAW related parameters: ###
* NRawSta:             Number of stations supporting RAW. NRawSta equals the largest AID specified in RAWConfigFile.
* RAWConfigFile:       RAW configuration is stored in this file.

The default RAWConfigFile "./OptimalRawGroup/RawConfig-32-2-2.txt" sets 2 RPSs (RAW Parameter Sets) to be broadcasted with beacons in cycles (e.g. Beacon1: RPS1, Beacon2: RPS2, Beacon3: RPS1, Beacon4: RPS2, ...). The first RPS contains 2 RAW groups for 63 stations, each RAW group contains 2 RAW slots. The second RPS contains 1 RAW group for 4 stations (64-67), where the RAW group contains 3 slots. This file consists of 6 lines:

```
2
2
0	  1	  1	  200	  2	  0	  1	29
0	  1	  1	  200	  2	  0	  30	63
1
0	  1	  1	  220	  3	  0	  64	67
```
line 1: NRPS = number of RPS elements

line x: NRAW_k = number of RAW Groups in the RPS k; x = (NRAW_0 + NRAW_1 + ... + NRAW_(k-1)) + 1 + k; NRAW_0 = 0 

        for RPS number k=1, line x=0+1+1=2 contains information on number of RAW groups in the RPS
        
        for RPS number k=2 and NRAW_1=2 (from line 2), line x=0+2+1+2=5 contains information on number of RAW groups in the RPS
        
line 3, line 4 and line 6: configuration of each individual RAW group, including

          * RawControl           Whether RAW can be accessed by any stations within the RAW group or only the paged stations within the RAW group.  
          * CrossSlotBoundary    Whether STAs are allowed to transmit after the assigned RAW slot boundary.
          * SlotFormat           Format of RAW slot count.                 
          * NRawSlotCount        Used for calculation of RAW slot duration.   
          * NRawSlotNum          Number of slots per RAW group.                     
          * Page                 Page index of the subset of AIDs.
          * Aid_start            Station with the lowest AID allocated in the RAW.
          * Aid_end              Station with the highest AID allocated in the RAW.


Notes:   
          1. RawControl, currently set to 0, RAW can be accessed by any stations within the RAW group.            
          2. CrossSlotBoundary, currenty set to 1, only cross slot boundary are supported.                    
          3. RAW slot duration = 500 us + NRawSlotCount * 120 us, NRawSlotCount is y = 11(8) bits   length when SlotFormat is set to 1(0), and NRawSlotNum is (14 - y) bits length.                                     
          4. The above  RAWConfigFile assumes BeaconInterval is 102400 us. Users can adjust the parameters based on their own needs.                       


### Wi-Fi mode parameters ###
* DataMode:           Data mode.  
* datarate:           Data rate of data mode.  
* bandWidth:          BandWidth of data mode.  

Note: Relation between the above 3 parameters and MCS is described in file "MCStoWifiMode".       

### Other parameters ###
* SimulationTime:     Simulatiom time in seconds after all stations get associated with AP.  
* payloadSize:        Size of payload.                   
* BeaconInterval:     Beacon interval time in us.    
* UdpInterval:        Traffic mode, station send one packet every UdpInterval seconds.  
* Nsta:               Number of total stations.  
* rho:                Maximal distance between AP and stations.   
* seed:               Seed of RandomVariableStream.
* TrafficPath:        Include traffic of each stations, packet sending interval can be automatically calcualted based on payloadSize. The above TrafficPath "./OptimalRawGroup/traffic/data-32-0.82.txt" contains traffic of 32 stations, and the total traffic is 0.82 Mbps.
* S1g1MfieldEnabled:     Packet using 1 Mhz bandwidth if set to "true".


### TIM and page slice parameters ###
* pagePeriod:       Number of Beacon Intervals between DTIM beacons that carry Page Slice element for the associated page
* pageIndex:        Index of the page (0-3) whose slices are served during beacon intervals within a page period, default value is 0
* pageSliceLength:  Number of blocks in each TIM for the associated page except for the last TIM (1-31)
* pageSliceCount:   Number of TIMs in a single page period (0-31), value 0 has special meaning
* blockOffset:      The 1st page slice starts with the block with blockOffset number, default value is 0
* timOffset:        Offset in number of Beacon Intervals from the DTIM that carries the first page slice of the page, default value is 0

    Example run: ./waf --run "test --pagePeriod=4 --pageSliceLength=8 --pageSliceCount=4"
    
    * pagePeriod=4: every 4th beacon is DTIM beacon that carries Page Slice element for pageIndex=0
    * pageSliceLength=8: each page slice cosists of 8 blocks, meaning that each page slice (PS) accomodates up to 512 stations (8 blocks * 8 subblocks * 8 stations)
      * (slice0: 1-512, slice1: 513-1024, slice2: 1025-1536, slice3: 1537-2048)
      * The last page slice can have different length.
   * pageSliceCount=4: 4 TIMs are scheduled in one page period.
    
    Note: RAW configuration must be in line with TIM and page configuration. If a RAW group is reserved for a station in beacon interval that does not correspond to its TIM, station will be asleep during that RAW.
    
    To configure a single page slice (whole page encoded in a single page slice), it is neccessary to set pageSliceCount to 0 and pageSliceLength to 1.

### Rate control Algorithm (RCA) ###
The 802.11ah nodes can always use the same MCS as specified by "Wi-Fi mode parameters" when "ConstantRateWifiManager" is used. The nodes can also adapt the MCSs dynamically when rata control algorithm is used. Details about Rate control Algorithms can be found on https://www.nsnam.org/docs/models/html/wifi-design.html#rate-control-algorithms.

An example of using MinstrelWifiManager is given in scratch/rca, where one mobile station continuously transmits 64-byte UDP packets to the AP, while moving from -500 m to 500 m relative to the centrally placed AP at the speed of 1 m/s.

`./waf --run "rca --seed=1 --simulationTime=60 --payloadSize=256"`


### Further reading
For more information on the implementation of the IEEE 802.11ah module for ns-3, check our [recent WNS3 paper on ResearchGate](https://www.researchgate.net/publication/324910418_Extension_of_the_IEEE_80211ah_ns-3_Simulation_Module).
