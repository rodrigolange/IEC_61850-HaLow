/* -*- Mode:C++; c-file-style:"gnu"; indent-tabs-mode:nil; -*- */
/*
 * Protocol-faithful GOOSE traffic with optional periodic SV and PTP load over
 * IEEE 802.11ah pure EDCA (no IP, no RAW/TIM, no wired network).
 *
 * Target: imec-idlab/IEEE-802.11ah-ns-3 (ns-3.23 based).
 *
 * The program deliberately installs PacketSocketHelper only.  There is no
 * InternetStackHelper, IPv4, UDP, TCP, ARP, or application-layer IP address.
 * GOOSE traffic uses protocol value 0x88B8 and carries a compact simulation
 * state header inside IEEE 802.11ah frames. This is a latency model, not a
 * wire-compatible ASN.1/BER IEC 61850-8-1 implementation. The configured MSDU
 * size accounts for the PDU's airtime effect; trace timestamps are packet tags
 * and consume no radio bytes.
 *
 * IMPORTANT FOR THIS PARTICULAR FORK
 * ----------------------------------
 * The imec-idlab fork registers its S1G MACs as ns3::ApWifiMac and
 * ns3::StaWifiMac (not as ns3::S1gApWifiMac/S1gStaWifiMac).  Its S1G beacon
 * implementation originally dereferenced RPS[0] even when no RAW assignment
 * existed.  This project carries a small compatibility fix in ApWifiMac and
 * StaWifiMac so an empty RPS is treated as contention-only EDCA.  We therefore:
 *
 *   1. keep WIFI_PHY_STANDARD_80211ah at the PHY;
 *   2. use QoS-enabled S1G ApWifiMac/StaWifiMac association;
 *   3. advertise an empty RPS (NRawStations=0 and SlotNum=0); and
 *   4. disable page slicing while keeping every station awake.
 *
 * Every GOOSE packet is tagged with user priority/TID 6, which maps to AC_VO.
 * Optional SV and PTP priorities are explicit experiment parameters.
 *
 * IEC 61850 GOOSE is normally link-layer multicast.  This old fork's HaLow AP
 * forwards associated unicast destinations and the all-stations group address,
 * but not arbitrary 01-0C-CD GOOSE multicast addresses.  We therefore use the
 * HaLow all-stations address, and each actuator accepts only its own goCbRefId.
 * Both radio hops are IEEE 802.11ah; no cable or second radio technology exists.
 */

#include "ns3/core-module.h"
#include "ns3/network-module.h"
#include "ns3/mobility-module.h"
#include "ns3/wifi-module.h"

#include "iec61850-traffic-model.h"

#include <algorithm>
#include <fstream>
#include <iomanip>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <vector>

using namespace ns3;
using namespace ns3::iec61850;

NS_LOG_COMPONENT_DEFINE ("Iec61850GooseEdca");

namespace
{

const double WARMUP_SECONDS = 5.0;
const double DEFAULT_EVENT_MIN_SECONDS = 300.0;
const double DEFAULT_EVENT_MAX_SECONDS = 600.0;

/**
 * Compact simulation representation of the GOOSE protocol data unit.
 *
 * A production IEC 61850 implementation would ASN.1/BER encode the complete
 * IECGoosePdu.  Here we intentionally use a fixed-width ns-3 Header so the
 * experiment can focus on retransmission, contention, delivery, and latency.
 * All multi-byte fields are serialized in network byte order.
 */
class GooseApduHeader : public Header
{
public:
  GooseApduHeader ()
    : m_goCbRefId (0),
      m_stNum (0),
      m_sqNum (0),
      m_timeAllowedToLiveMs (0)
  {
  }

  static TypeId GetTypeId (void)
  {
    static TypeId tid = TypeId ("ns3::GooseApduHeader")
      .SetParent<Header> ()
      .AddConstructor<GooseApduHeader> ();
    return tid;
  }

  virtual TypeId GetInstanceTypeId (void) const
  {
    return GetTypeId ();
  }

  virtual uint32_t GetSerializedSize (void) const
  {
    // Compact simulation state only. Instrumentation lives in LatencyTraceTag.
    return 4 * 4;
  }

  virtual void Serialize (Buffer::Iterator start) const
  {
    start.WriteHtonU32 (m_goCbRefId);
    start.WriteHtonU32 (m_stNum);
    start.WriteHtonU32 (m_sqNum);
    start.WriteHtonU32 (m_timeAllowedToLiveMs);
  }

  virtual uint32_t Deserialize (Buffer::Iterator start)
  {
    NS_LOG_DEBUG ("Deserializing GOOSE header from buffer size " << start.GetSize ());
    m_goCbRefId = start.ReadNtohU32 ();
    m_stNum = start.ReadNtohU32 ();
    m_sqNum = start.ReadNtohU32 ();
    m_timeAllowedToLiveMs = start.ReadNtohU32 ();
    return GetSerializedSize ();
  }

  virtual void Print (std::ostream &os) const
  {
    os << "goCbRefId=" << m_goCbRefId
       << " stNum=" << m_stNum
       << " sqNum=" << m_sqNum
       << " TALms=" << m_timeAllowedToLiveMs;
  }

  void SetGoCbRefId (uint32_t value) { m_goCbRefId = value; }
  void SetStNum (uint32_t value) { m_stNum = value; }
  void SetSqNum (uint32_t value) { m_sqNum = value; }
  void SetTimeAllowedToLiveMs (uint32_t value) { m_timeAllowedToLiveMs = value; }

  uint32_t GetGoCbRefId (void) const { return m_goCbRefId; }
  uint32_t GetStNum (void) const { return m_stNum; }
  uint32_t GetSqNum (void) const { return m_sqNum; }
  uint32_t GetTimeAllowedToLiveMs (void) const { return m_timeAllowedToLiveMs; }

private:
  uint32_t m_goCbRefId;             //!< Logical sensor/actuator pair (1..10).
  uint32_t m_stNum;                 //!< IEC 61850 state number.
  uint32_t m_sqNum;                 //!< Sequence number within the state.
  uint32_t m_timeAllowedToLiveMs;   //!< Receiver validity interval.
};

NS_OBJECT_ENSURE_REGISTERED (GooseApduHeader);
NS_OBJECT_ENSURE_REGISTERED (LatencyTraceTag);
NS_OBJECT_ENSURE_REGISTERED (StreamTraceTag);

/** Compact flow identifier carried by periodic SV and PTP frames. */
class PeriodicStreamHeader : public Header
{
public:
  PeriodicStreamHeader () : m_flowId (0), m_sequence (0) {}

  static TypeId GetTypeId (void)
  {
    static TypeId tid = TypeId ("ns3::PeriodicStreamHeader")
      .SetParent<Header> ()
      .AddConstructor<PeriodicStreamHeader> ();
    return tid;
  }

  virtual TypeId GetInstanceTypeId (void) const { return GetTypeId (); }
  virtual uint32_t GetSerializedSize (void) const { return 12; }
  virtual void Serialize (Buffer::Iterator start) const
  {
    start.WriteHtonU32 (m_flowId);
    start.WriteHtonU64 (m_sequence);
  }
  virtual uint32_t Deserialize (Buffer::Iterator start)
  {
    m_flowId = start.ReadNtohU32 ();
    m_sequence = start.ReadNtohU64 ();
    return GetSerializedSize ();
  }
  virtual void Print (std::ostream &os) const
  {
    os << "flowId=" << m_flowId << " sequence=" << m_sequence;
  }
  void SetFlowId (uint32_t value) { m_flowId = value; }
  void SetSequence (uint64_t value) { m_sequence = value; }
  uint32_t GetFlowId (void) const { return m_flowId; }
  uint64_t GetSequence (void) const { return m_sequence; }

private:
  uint32_t m_flowId;
  uint64_t m_sequence;
};

NS_OBJECT_ENSURE_REGISTERED (PeriodicStreamHeader);

struct EventKey
{
  uint32_t pairId;
  uint32_t stNum;

  bool operator< (const EventKey &other) const
  {
    return pairId < other.pairId ||
      (pairId == other.pairId && stNum < other.stNum);
  }
};

struct EventRecord
{
  EventRecord ()
    : pairId (0), stNum (0), kind (EVENT_INDEPENDENT), eventStartNs (0),
      delivered (false), recovered (false), firstSqNum (0), firstTxTimeNs (0),
      networkRxTimeNs (0), rxTimeNs (0), latencyNs (0),
      publisherProcessingNs (0), subscriberProcessingNs (0)
  {
  }

  uint32_t pairId;
  uint32_t stNum;
  EventKind kind;
  uint64_t eventStartNs;
  bool delivered;
  bool recovered;
  uint32_t firstSqNum;
  uint64_t firstTxTimeNs;
  uint64_t networkRxTimeNs;
  uint64_t rxTimeNs;
  uint64_t latencyNs;
  uint64_t publisherProcessingNs;
  uint64_t subscriberProcessingNs;
};

struct StreamAggregate
{
  StreamAggregate ()
    : type (MESSAGE_GOOSE), flowId (0), tid (0), frameSize (0), periodNs (0),
      sent (0), received (0), sumLatencyNs (0), minLatencyNs (0), maxLatencyNs (0)
  {
  }

  MessageType type;
  uint32_t flowId;
  uint8_t tid;
  uint32_t frameSize;
  uint64_t periodNs;
  uint64_t sent;
  uint64_t received;
  uint64_t sumLatencyNs;
  uint64_t minLatencyNs;
  uint64_t maxLatencyNs;
};

/** Per-flow frame response times for paper-style GOOSE, SV and PTP workloads. */
class StreamStatistics
{
public:
  void RegisterFlow (MessageType type, uint32_t flowId, uint8_t tid,
                     uint32_t frameSize, Time period)
  {
    const std::pair<MessageType, uint32_t> key = std::make_pair (type, flowId);
    StreamAggregate &record = m_streams[key];
    record.type = type;
    record.flowId = flowId;
    record.tid = tid;
    record.frameSize = frameSize;
    record.periodNs = static_cast<uint64_t> (period.GetNanoSeconds ());
  }

  void RecordSent (MessageType type, uint32_t flowId)
  {
    ++m_streams[std::make_pair (type, flowId)].sent;
  }

  void RecordReceived (MessageType type, uint32_t flowId,
                       uint64_t txTimeNs, uint64_t rxTimeNs)
  {
    StreamAggregate &record = m_streams[std::make_pair (type, flowId)];
    const uint64_t latencyNs = rxTimeNs >= txTimeNs ? rxTimeNs - txTimeNs : 0;
    ++record.received;
    record.sumLatencyNs += latencyNs;
    if (record.received == 1)
      {
        record.minLatencyNs = latencyNs;
      }
    else
      {
        record.minLatencyNs = std::min (record.minLatencyNs, latencyNs);
      }
    record.maxLatencyNs = std::max (record.maxLatencyNs, latencyNs);
  }

  void WriteCsv (const std::string &fileName) const
  {
    std::ofstream out (fileName.c_str (), std::ios::out | std::ios::trunc);
    if (!out.is_open ())
      {
        NS_FATAL_ERROR ("Cannot open stream metrics CSV output file: " << fileName);
      }
    out << "message_type,flow_id,tid,frame_size_bytes,period_ms,frames_sent,"
           "frames_received,delivery_percent,min_latency_us,avg_latency_us,"
           "max_latency_us,max_latency_ms,tt6_compliant\n";
    for (std::map<std::pair<MessageType, uint32_t>, StreamAggregate>::const_iterator
         it = m_streams.begin (); it != m_streams.end (); ++it)
      {
        const StreamAggregate &r = it->second;
        const double delivery = r.sent == 0 ? 0.0 : 100.0 * r.received / r.sent;
        const double averageNs = r.received == 0 ? 0.0 :
          static_cast<double> (r.sumLatencyNs) / r.received;
        out << MessageTypeName (r.type) << ',' << r.flowId << ','
            << static_cast<uint32_t> (r.tid) << ',' << r.frameSize << ','
            << std::fixed << std::setprecision (6)
            << static_cast<double> (r.periodNs) / 1e6 << ',' << r.sent << ','
            << r.received << ',' << delivery << ',';
        if (r.received > 0)
          {
            out << static_cast<double> (r.minLatencyNs) / 1e3 << ','
                << averageNs / 1e3 << ','
                << static_cast<double> (r.maxLatencyNs) / 1e3 << ','
                << static_cast<double> (r.maxLatencyNs) / 1e6 << ','
                << (r.sent > 0 && r.received == r.sent &&
                    r.maxLatencyNs <= UINT64_C (3000000) ? 1 : 0);
          }
        else
          {
            out << ",,,,0";
          }
        out << '\n';
      }
  }

  void PrintSummary (void) const
  {
    std::cout << "\nPeriodic/frame response-time streams:\n";
    for (std::map<std::pair<MessageType, uint32_t>, StreamAggregate>::const_iterator
         it = m_streams.begin (); it != m_streams.end (); ++it)
      {
        const StreamAggregate &r = it->second;
        std::cout << "  " << MessageTypeName (r.type) << " flow " << r.flowId
                  << ": " << r.received << "/" << r.sent << " received";
        if (r.received > 0)
          {
            std::cout << ", max=" << std::fixed << std::setprecision (3)
                      << static_cast<double> (r.maxLatencyNs) / 1e3 << " us";
          }
        std::cout << '\n';
      }
  }

private:
  static const char *MessageTypeName (MessageType type)
  {
    switch (type)
      {
      case MESSAGE_GOOSE: return "GOOSE";
      case MESSAGE_SAMPLED_VALUES: return "SV";
      case MESSAGE_PTP: return "PTP";
      }
    return "UNKNOWN";
  }

  std::map<std::pair<MessageType, uint32_t>, StreamAggregate> m_streams;
};

/** Central collection point for frame counters and first-delivery event data. */
class GooseStatistics
{
public:
  GooseStatistics () : m_framesSent (0), m_framesReceived (0), m_streamStats (0) {}

  void SetStreamStatistics (StreamStatistics *streamStats)
  {
    m_streamStats = streamStats;
  }

  void FrameSent (uint32_t pairId)
  {
    ++m_framesSent;
    if (m_streamStats)
      {
        m_streamStats->RecordSent (MESSAGE_GOOSE, pairId);
      }
  }

  void RegisterEvent (uint32_t pairId, uint32_t stNum, EventKind kind,
                      uint64_t eventStartNs, uint64_t publisherProcessingNs)
  {
    EventKey key = { pairId, stNum };
    EventRecord record;
    record.pairId = pairId;
    record.stNum = stNum;
    record.kind = kind;
    record.eventStartNs = eventStartNs;
    record.publisherProcessingNs = publisherProcessingNs;
    m_events[key] = record;
  }

  void FrameReceived (uint32_t actuatorPairId, const GooseApduHeader &header,
                      const LatencyTraceTag &trace, uint64_t networkRxTimeNs,
                      uint64_t deliveryTimeNs)
  {
    // Broadcast is used at L2; logical pair filtering is therefore essential.
    if (header.GetGoCbRefId () != actuatorPairId)
      {
        return;
      }

    // Count only frames accepted by their intended logical actuator.  Each
    // wireless broadcast is physically heard by all actuator STAs.
    ++m_framesReceived;
    if (m_streamStats)
      {
        m_streamStats->RecordReceived (MESSAGE_GOOSE, actuatorPairId,
          trace.GetTxTimeNs (), networkRxTimeNs);
      }

    // Stable-state GOOSE heartbeats are stream measurements but not physical
    // events, so they do not enter the event-compliance data set.
    if (header.GetStNum () == 0)
      {
        return;
      }

    EventKey key = { header.GetGoCbRefId (), header.GetStNum () };
    std::map<EventKey, EventRecord>::iterator it = m_events.find (key);
    if (it == m_events.end () || it->second.delivered)
      {
        return;
      }

    EventRecord &record = it->second;
    record.delivered = true;
    record.recovered = header.GetSqNum () > 0;
    record.firstSqNum = header.GetSqNum ();
    record.firstTxTimeNs = trace.GetTxTimeNs ();
    record.networkRxTimeNs = networkRxTimeNs;
    record.rxTimeNs = deliveryTimeNs;
    record.subscriberProcessingNs = deliveryTimeNs >= networkRxTimeNs ?
      deliveryTimeNs - networkRxTimeNs : 0;
    const uint64_t startNs = trace.GetEventStartNs ();
    record.latencyNs = deliveryTimeNs >= startNs ? deliveryTimeNs - startNs : 0;
  }

  void WriteCsv (const std::string &fileName) const
  {
    std::ofstream out (fileName.c_str (), std::ios::out | std::ios::trunc);
    if (!out.is_open ())
      {
        NS_FATAL_ERROR ("Cannot open CSV output file: " << fileName);
      }

    out << "pair_id,st_num,event_type,event_start_ns,delivered,"
           "recovered_via_retransmission,first_sq_num,first_tx_time_ns,"
           "network_rx_time_ns,rx_time_ns,latency_ns,latency_ms,"
           "mac_network_latency_ns,publisher_processing_latency_ns,"
           "retransmission_wait_ns,subscriber_processing_latency_ns,"
           "tt6_pass,tt5_pass,tt4_pass,tt3_pass,tt2_pass,tt1_pass,"
           "tt0_late_delivered\n";
    for (std::map<EventKey, EventRecord>::const_iterator it = m_events.begin ();
         it != m_events.end (); ++it)
      {
        const EventRecord &r = it->second;
        out << r.pairId << ',' << r.stNum << ',' << EventKindToString (r.kind) << ','
            << r.eventStartNs << ',' << (r.delivered ? 1 : 0) << ','
            << (r.recovered ? 1 : 0) << ',';
        if (r.delivered)
          {
            out << r.firstSqNum << ',' << r.firstTxTimeNs << ','
                << r.networkRxTimeNs << ',' << r.rxTimeNs << ','
                << r.latencyNs << ','
                << std::fixed << std::setprecision (9)
                << static_cast<double> (r.latencyNs) / 1e6 << ','
                << (r.networkRxTimeNs >= r.firstTxTimeNs ?
                    r.networkRxTimeNs - r.firstTxTimeNs : 0) << ','
                << r.publisherProcessingNs << ','
                << (r.firstTxTimeNs >= r.eventStartNs + r.publisherProcessingNs ?
                    r.firstTxTimeNs - r.eventStartNs - r.publisherProcessingNs : 0)
                << ',' << r.subscriberProcessingNs;
          }
        else
          {
            out << ",,,,,,,,,,";
          }
        // Per-event flags make every cumulative TT class directly plottable.
        out << ',' << (r.delivered && r.latencyNs <= UINT64_C (3000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs <= UINT64_C (10000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs <= UINT64_C (20000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs <= UINT64_C (100000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs <= UINT64_C (500000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs <= UINT64_C (1000000000) ? 1 : 0)
            << ',' << (r.delivered && r.latencyNs > UINT64_C (1000000000) ? 1 : 0);
        out << '\n';
      }
  }

  /**
   * Export cumulative IEC 61850-5 transfer-time compliance.
   *
   * A registered state change is the statistical unit.  It passes a class
   * only when its first valid copy is received within that class deadline;
   * an event with no received copy is therefore a failure, not missing data.
   * An active publisher IED passes only if every event it generated passes.
   */
  void WriteTtComplianceCsv (const std::string &fileName) const
  {
    struct TtSpec
    {
      const char *name;
      uint64_t deadlineNs;
      const char *application;
    };
    static const TtSpec classes[] = {
      { "TT6",  UINT64_C (3000000),    "trips/blockings" },
      { "TT5",  UINT64_C (10000000),   "releases/status changes" },
      { "TT4",  UINT64_C (20000000),   "fast automatic interactions" },
      { "TT3",  UINT64_C (100000000),  "slow automatic interactions" },
      { "TT2",  UINT64_C (500000000),  "operator commands" },
      { "TT1",  UINT64_C (1000000000), "events/alarms" }
    };

    std::ofstream out (fileName.c_str (), std::ios::out | std::ios::trunc);
    if (!out.is_open ())
      {
        NS_FATAL_ERROR ("Cannot open TT compliance CSV output file: " << fileName);
      }
    out << "tt_class,deadline_ms,application,event_total,event_compliant,"
           "event_compliance_percent,publisher_ieds_tested,"
           "publisher_ieds_compliant,ied_compliance_percent\n";

    for (uint32_t c = 0; c < sizeof (classes) / sizeof (classes[0]); ++c)
      {
        uint64_t eventTotal = 0;
        uint64_t eventCompliant = 0;
        std::map<uint32_t, bool> iedCompliant;
        for (std::map<EventKey, EventRecord>::const_iterator it = m_events.begin ();
             it != m_events.end (); ++it)
          {
            const EventRecord &r = it->second;
            const bool pass = r.delivered && r.latencyNs <= classes[c].deadlineNs;
            ++eventTotal;
            eventCompliant += pass ? 1 : 0;
            if (iedCompliant.find (r.pairId) == iedCompliant.end ())
              {
                iedCompliant[r.pairId] = true;
              }
            iedCompliant[r.pairId] = iedCompliant[r.pairId] && pass;
          }

        uint64_t compliantIeds = 0;
        for (std::map<uint32_t, bool>::const_iterator it = iedCompliant.begin ();
             it != iedCompliant.end (); ++it)
          {
            compliantIeds += it->second ? 1 : 0;
          }
        const double eventPct = eventTotal == 0 ? 0.0 :
          100.0 * eventCompliant / eventTotal;
        const double iedPct = iedCompliant.empty () ? 0.0 :
          100.0 * compliantIeds / iedCompliant.size ();
        out << classes[c].name << ',' << classes[c].deadlineNs / 1e6 << ','
            << classes[c].application << ',' << eventTotal << ','
            << eventCompliant << ',' << std::fixed << std::setprecision (6)
            << eventPct << ',' << iedCompliant.size () << ',' << compliantIeds
            << ',' << iedPct << '\n';
      }

    // TT0 is a descriptive non-real-time bin, not a deadline to be passed.
    uint64_t lateDelivered = 0;
    for (std::map<EventKey, EventRecord>::const_iterator it = m_events.begin ();
         it != m_events.end (); ++it)
      {
        lateDelivered += (it->second.delivered &&
                          it->second.latencyNs > UINT64_C (1000000000)) ? 1 : 0;
      }
    const double tt0Pct = m_events.empty () ? 0.0 :
      100.0 * lateDelivered / m_events.size ();
    out << "TT0,>1000,files/events/log contents," << m_events.size () << ','
        << lateDelivered << ',' << std::fixed << std::setprecision (6) << tt0Pct
        << ",,,\n";
  }

  void PrintSummary (void) const
  {
    std::cout << "\n================ IEC 61850 GOOSE / EDCA results ================\n";
    std::cout << "Total GOOSE frames sent:     " << m_framesSent << '\n';
    std::cout << "Total valid frames received: " << m_framesReceived << '\n';
    PrintCategory ("Overall", -1);
    PrintCategory ("Independent events", EVENT_INDEPENDENT);
    PrintCategory ("Coincident-burst events", EVENT_COINCIDENT);
    PrintTtCompliance ();
    std::cout << "=================================================================\n";
  }

private:
  void PrintTtCompliance (void) const
  {
    struct BriefTt { const char *name; uint64_t deadlineNs; };
    static const BriefTt classes[] = {
      { "TT6", UINT64_C (3000000) }, { "TT5", UINT64_C (10000000) },
      { "TT4", UINT64_C (20000000) }, { "TT3", UINT64_C (100000000) },
      { "TT2", UINT64_C (500000000) }, { "TT1", UINT64_C (1000000000) }
    };
    std::cout << "\nIEC 61850-5 cumulative TT deadline compliance"
              << " (undelivered events fail):\n";
    for (uint32_t c = 0; c < sizeof (classes) / sizeof (classes[0]); ++c)
      {
        uint64_t pass = 0;
        for (std::map<EventKey, EventRecord>::const_iterator it = m_events.begin ();
             it != m_events.end (); ++it)
          {
            pass += (it->second.delivered &&
                     it->second.latencyNs <= classes[c].deadlineNs) ? 1 : 0;
          }
        const double pct = m_events.empty () ? 0.0 : 100.0 * pass / m_events.size ();
        std::cout << "  " << classes[c].name << " <= "
                  << classes[c].deadlineNs / 1e6 << " ms: " << pass << " / "
                  << m_events.size () << " (" << std::fixed << std::setprecision (3)
                  << pct << "%)\n";
      }
  }

  void PrintCategory (const std::string &label, int kindFilter) const
  {
    uint64_t expected = 0;
    uint64_t delivered = 0;
    uint64_t recovered = 0;
    uint64_t sumNs = 0;
    uint64_t minNs = std::numeric_limits<uint64_t>::max ();
    uint64_t maxNs = 0;

    for (std::map<EventKey, EventRecord>::const_iterator it = m_events.begin ();
         it != m_events.end (); ++it)
      {
        const EventRecord &r = it->second;
        if (kindFilter >= 0 && static_cast<int> (r.kind) != kindFilter)
          {
            continue;
          }
        ++expected;
        if (!r.delivered)
          {
            continue;
          }
        ++delivered;
        recovered += r.recovered ? 1 : 0;
        sumNs += r.latencyNs;
        minNs = std::min (minNs, r.latencyNs);
        maxNs = std::max (maxNs, r.latencyNs);
      }

    const double reliability = expected == 0 ? 0.0 : 100.0 * delivered / expected;
    std::cout << "\n" << label << ":\n"
              << "  Generated / first-delivered: " << expected << " / " << delivered << '\n'
              << "  Event delivery reliability: " << std::fixed << std::setprecision (3)
              << reliability << "%\n"
              << "  Recovered via retransmission: " << recovered << '\n';
    if (delivered > 0)
      {
        std::cout << "  Latency min / avg / max: " << std::setprecision (6)
                  << static_cast<double> (minNs) / 1e6 << " / "
                  << static_cast<double> (sumNs) / delivered / 1e6 << " / "
                  << static_cast<double> (maxNs) / 1e6 << " ms\n";
      }
    else
      {
        std::cout << "  Latency min / avg / max: n/a\n";
      }
  }

  uint64_t m_framesSent;
  uint64_t m_framesReceived;
  StreamStatistics *m_streamStats;
  std::map<EventKey, EventRecord> m_events;
};

/**
 * One IEC 61850 GOOSE publisher, installed on one sensor STA.
 *
 * The single m_sendEvent is the GOOSE state-machine timer.  A physical event
 * cancels it, increments stNum, resets sqNum, waits the configured publisher
 * processing delay (zero by default), and starts the T1, 2*T1, 4*T1, ...
 * retransmission curve. Once the next interval reaches T0, transmission returns
 * to the periodic steady-state heartbeat.
 */
class GoosePublisher : public Application
{
public:
  GoosePublisher ()
    : m_pairId (0), m_t0 (Seconds (10)), m_t1 (MilliSeconds (4)),
      m_stats (0), m_stNum (0), m_sqNum (0), m_eventStartNs (0),
      m_eventKind (EVENT_INDEPENDENT), m_inBurst (false), m_running (false),
      m_eventsEnabled (true), m_eventMinSeconds (DEFAULT_EVENT_MIN_SECONDS),
      m_eventMaxSeconds (DEFAULT_EVENT_MAX_SECONDS)
  {
    m_independentRv = CreateObject<UniformRandomVariable> ();
  }

  void Configure (uint32_t pairId, Ptr<NetDevice> device,
                  const TrafficProfile &profile, Time t0, Time t1,
                  GooseStatistics *stats, bool eventsEnabled,
                  double eventMinSeconds, double eventMaxSeconds)
  {
    m_pairId = pairId;
    m_device = device;
    m_profile = profile;
    m_t0 = t0;
    m_t1 = t1;
    m_stats = stats;
    m_eventsEnabled = eventsEnabled;
    m_eventMinSeconds = eventMinSeconds;
    m_eventMaxSeconds = eventMaxSeconds;
  }

  int64_t AssignStreams (int64_t stream)
  {
    m_independentRv->SetStream (stream);
    return 1;
  }

  /** Called by either the local independent process or the global burst source. */
  void TriggerPhysicalEvent (EventKind kind)
  {
    if (!m_running)
      {
        return;
      }

    Simulator::Cancel (m_sendEvent);
    Simulator::Cancel (m_processingEvent);
    ++m_stNum;
    m_sqNum = 0;
    m_eventStartNs = static_cast<uint64_t> (Simulator::Now ().GetNanoSeconds ());
    m_eventKind = kind;
    m_inBurst = true;

    m_stats->RegisterEvent (m_pairId, m_stNum, kind, m_eventStartNs,
      static_cast<uint64_t> (m_profile.publisherProcessingDelay.GetNanoSeconds ()));
    // Publisher IED processing is explicit. The default remains zero so legacy
    // campaign results retain their original best-case assumption.
    m_processingEvent = Simulator::Schedule (m_profile.publisherProcessingDelay,
      &GoosePublisher::BeginEventBurst, this);
  }

private:
  virtual void StartApplication (void)
  {
    m_running = true;
    m_socket = Socket::CreateSocket (GetNode (), PacketSocketFactory::GetTypeId ());

    PacketSocketAddress local;
    local.SetSingleDevice (m_device->GetIfIndex ());
    local.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Bind (local) != 0, "GOOSE publisher PacketSocket bind failed");

    PacketSocketAddress remote;
    remote.SetSingleDevice (m_device->GetIfIndex ());
    remote.SetPhysicalAddress (Mac48Address::GetBroadcast ());
    remote.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Connect (remote) != 0, "GOOSE publisher PacketSocket connect failed");

    // Traffic begins only after association warmup because the Application's
    // StartTime is set to WARMUP_SECONDS in main().
    SendFrame (m_t0); // initial steady-state publication, stNum=0, sqNum=0
    m_sendEvent = Simulator::Schedule (m_t0, &GoosePublisher::Heartbeat, this);
    if (m_eventsEnabled)
      {
        ScheduleNextIndependentEvent ();
      }
  }

  virtual void StopApplication (void)
  {
    m_running = false;
    Simulator::Cancel (m_sendEvent);
    Simulator::Cancel (m_independentEvent);
    Simulator::Cancel (m_processingEvent);
    if (m_socket)
      {
        m_socket->Close ();
      }
  }

  void Heartbeat (void)
  {
    if (!m_running)
      {
        return;
      }
    m_inBurst = false;
    ++m_sqNum;
    SendFrame (m_t0);
    m_sendEvent = Simulator::Schedule (m_t0, &GoosePublisher::Heartbeat, this);
  }

  void BeginEventBurst (void)
  {
    if (!m_running)
      {
        return;
      }
    m_currentInterval = m_t1;
    SendFrame (m_t1);
    ScheduleAfterCurrentInterval ();
  }

  void Retransmit (void)
  {
    if (!m_running)
      {
        return;
      }
    ++m_sqNum;
    Time doubled = m_currentInterval + m_currentInterval;
    if (doubled >= m_t0)
      {
        // TAL must describe the interval *after this frame*, not the interval
        // that elapsed before it. The next publication is the T0 heartbeat.
        SendFrame (m_t0);
        // The next T0 publication is the first steady-state heartbeat.
        m_inBurst = false;
        m_sendEvent = Simulator::Schedule (m_t0, &GoosePublisher::Heartbeat, this);
      }
    else
      {
        m_currentInterval = doubled;
        SendFrame (m_currentInterval);
        ScheduleAfterCurrentInterval ();
      }
  }

  void ScheduleAfterCurrentInterval (void)
  {
    m_sendEvent = Simulator::Schedule (m_currentInterval,
                                       &GoosePublisher::Retransmit, this);
  }

  void SendFrame (Time nextPublicationInterval)
  {
    GooseApduHeader header;
    header.SetGoCbRefId (m_pairId);
    header.SetStNum (m_stNum);
    header.SetSqNum (m_sqNum);

    // TAL is twice the expected time to the next publication, capped to uint32.
    const uint64_t talMs64 = static_cast<uint64_t> (
      2 * nextPublicationInterval.GetMilliSeconds ());
    header.SetTimeAllowedToLiveMs (static_cast<uint32_t> (
      std::min<uint64_t> (talMs64, std::numeric_limits<uint32_t>::max ())));

    NS_ABORT_MSG_IF (m_profile.msduSize < header.GetSerializedSize (),
                     "GOOSE MSDU size is smaller than the compact header");
    Ptr<Packet> packet = Create<Packet> (
      m_profile.msduSize - header.GetSerializedSize ());
    packet->AddHeader (header);

    // Measurement metadata is deliberately outside the PDU and consumes no
    // simulated radio bytes. This keeps packet size independent of tracing.
    LatencyTraceTag trace;
    trace.Set (m_eventStartNs,
      static_cast<uint64_t> (Simulator::Now ().GetNanoSeconds ()),
      m_eventKind, m_stNum > 0);
    packet->AddPacketTag (trace);

    packet->AddPacketTag (QosTag (m_profile.tid));
    const int sent = m_socket->Send (packet);
    if (sent >= 0)
      {
        m_stats->FrameSent (m_pairId);
      }
    else
      {
        NS_LOG_WARN ("Pair " << m_pairId << " PacketSocket::Send failed at "
                     << Simulator::Now ().GetSeconds () << " s");
      }
  }

  void ScheduleNextIndependentEvent (void)
  {
    const Time delay = Seconds (m_independentRv->GetValue (m_eventMinSeconds,
                                                           m_eventMaxSeconds));
    m_independentEvent = Simulator::Schedule (delay,
      &GoosePublisher::IndependentEvent, this);
  }

  void IndependentEvent (void)
  {
    TriggerPhysicalEvent (EVENT_INDEPENDENT);
    ScheduleNextIndependentEvent ();
  }

  uint32_t m_pairId;
  Ptr<NetDevice> m_device;
  Ptr<Socket> m_socket;
  TrafficProfile m_profile;
  Time m_t0;
  Time m_t1;
  GooseStatistics *m_stats;
  uint32_t m_stNum;
  uint32_t m_sqNum;
  uint64_t m_eventStartNs;
  EventKind m_eventKind;
  bool m_inBurst;
  bool m_running;
  bool m_eventsEnabled;
  double m_eventMinSeconds;
  double m_eventMaxSeconds;
  Time m_currentInterval;
  EventId m_sendEvent;
  EventId m_independentEvent;
  EventId m_processingEvent;
  Ptr<UniformRandomVariable> m_independentRv;
};

/** PacketSocket receive endpoint on one actuator STA. */
class GooseSubscriber : public Application
{
public:
  GooseSubscriber ()
    : m_pairId (0), m_stats (0), m_hasState (false), m_lastStNum (0),
      m_lastSqNum (0), m_expiryNs (0), m_rejectedFrames (0), m_expiredStates (0)
  {
  }

  void Configure (uint32_t pairId, Ptr<NetDevice> device,
                  const TrafficProfile &profile, GooseStatistics *stats)
  {
    m_pairId = pairId;
    m_device = device;
    m_profile = profile;
    m_stats = stats;
  }

private:
  virtual void StartApplication (void)
  {
    m_socket = Socket::CreateSocket (GetNode (), PacketSocketFactory::GetTypeId ());
    PacketSocketAddress local;
    local.SetSingleDevice (m_device->GetIfIndex ());
    local.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Bind (local) != 0, "GOOSE subscriber PacketSocket bind failed");
    m_socket->SetRecvCallback (MakeCallback (&GooseSubscriber::Receive, this));
  }

  virtual void StopApplication (void)
  {
    if (m_socket)
      {
        m_socket->Close ();
      }
  }

  void Receive (Ptr<Socket> socket)
  {
    Address from;
    Ptr<Packet> packet;
    while ((packet = socket->RecvFrom (from)))
      {
        GooseApduHeader header;
        NS_LOG_DEBUG ("Actuator " << m_pairId << " received packet size="
                      << packet->GetSize () << " uid=" << packet->GetUid ());
        if (packet->GetSize () < header.GetSerializedSize ())
          {
            NS_LOG_WARN ("Actuator " << m_pairId << " received undersized GOOSE frame");
            continue;
          }
        LatencyTraceTag trace;
        if (!packet->PeekPacketTag (trace))
          {
            NS_LOG_WARN ("Actuator " << m_pairId
                         << " received GOOSE without latency trace tag");
            continue;
          }
        packet->RemoveHeader (header);

        if (header.GetGoCbRefId () != m_pairId)
          {
            continue;
          }

        const uint64_t nowNs = static_cast<uint64_t> (
          Simulator::Now ().GetNanoSeconds ());
        if (m_hasState && nowNs > m_expiryNs)
          {
            m_hasState = false;
            ++m_expiredStates;
          }

        // Accept a new state, or a strictly newer repetition of the current
        // state. Duplicates and out-of-order frames are not valid deliveries.
        const bool valid = !m_hasState || header.GetStNum () > m_lastStNum ||
          (header.GetStNum () == m_lastStNum && header.GetSqNum () > m_lastSqNum);
        if (!valid)
          {
            ++m_rejectedFrames;
            continue;
          }

        m_hasState = true;
        m_lastStNum = header.GetStNum ();
        m_lastSqNum = header.GetSqNum ();
        const uint64_t talNs = static_cast<uint64_t> (
          MilliSeconds (header.GetTimeAllowedToLiveMs ()).GetNanoSeconds ());
        m_expiryNs = nowNs + talNs;

        Simulator::Schedule (m_profile.subscriberProcessingDelay,
          &GooseSubscriber::CompleteDelivery, this, header, trace, nowNs);
      }
  }

  void CompleteDelivery (GooseApduHeader header, LatencyTraceTag trace,
                         uint64_t networkRxTimeNs)
  {
    const uint64_t deliveryTimeNs = static_cast<uint64_t> (
      Simulator::Now ().GetNanoSeconds ());
    m_stats->FrameReceived (m_pairId, header, trace, networkRxTimeNs,
                            deliveryTimeNs);
  }

  uint32_t m_pairId;
  Ptr<NetDevice> m_device;
  Ptr<Socket> m_socket;
  TrafficProfile m_profile;
  GooseStatistics *m_stats;
  bool m_hasState;
  uint32_t m_lastStNum;
  uint32_t m_lastSqNum;
  uint64_t m_expiryNs;
  uint64_t m_rejectedFrames;
  uint64_t m_expiredStates;
};

/**
 * Installs one complete logical IED flow from a data-only IedPairConfig.
 *
 * Topology construction is intentionally independent of application creation:
 * adding an IED is now one entry in the configuration vector. A future
 * SampledValuesIedInstaller can consume the same IedPairConfig and
 * TrafficProfile without changing the HaLow PHY/MAC setup.
 */
class GooseIedInstaller
{
public:
  GooseIedInstaller (GooseStatistics *stats, Time t0, Time t1,
                     Time publisherStart, Time stop, bool eventsEnabled,
                     double eventMinSeconds, double eventMaxSeconds)
    : m_stats (stats), m_t0 (t0), m_t1 (t1),
      m_publisherStart (publisherStart), m_stop (stop),
      m_eventsEnabled (eventsEnabled), m_eventMinSeconds (eventMinSeconds),
      m_eventMaxSeconds (eventMaxSeconds)
  {
  }

  Ptr<GoosePublisher> Install (const IedPairConfig &config, int64_t stream) const
  {
    NS_ABORT_MSG_IF (config.profile.type != MESSAGE_GOOSE,
                     "GooseIedInstaller requires a GOOSE traffic profile");

    Ptr<GooseSubscriber> subscriber = CreateObject<GooseSubscriber> ();
    subscriber->Configure (config.flowId, config.subscriberDevice,
                           config.profile, m_stats);
    config.subscriberNode->AddApplication (subscriber);
    subscriber->SetStartTime (Seconds (0.0));
    subscriber->SetStopTime (m_stop);

    Ptr<GoosePublisher> publisher = CreateObject<GoosePublisher> ();
    publisher->Configure (config.flowId, config.publisherDevice,
                          config.profile, m_t0, m_t1, m_stats, m_eventsEnabled,
                          m_eventMinSeconds, m_eventMaxSeconds);
    publisher->AssignStreams (stream);
    config.publisherNode->AddApplication (publisher);
    publisher->SetStartTime (m_publisherStart);
    publisher->SetStopTime (m_stop);
    return publisher;
  }

private:
  GooseStatistics *m_stats;
  Time m_t0;
  Time m_t1;
  Time m_publisherStart;
  Time m_stop;
  bool m_eventsEnabled;
  double m_eventMinSeconds;
  double m_eventMaxSeconds;
};

/** Periodic Layer-2 publisher used for Sampled Values and optional PTP load. */
class PeriodicStreamPublisher : public Application
{
public:
  PeriodicStreamPublisher ()
    : m_flowId (0), m_period (MilliSeconds (1)), m_stats (0), m_sequence (0),
      m_running (false)
  {
  }

  void Configure (uint32_t flowId, Ptr<NetDevice> device,
                  const TrafficProfile &profile, Time period,
                  StreamStatistics *stats)
  {
    m_flowId = flowId;
    m_device = device;
    m_profile = profile;
    m_period = period;
    m_stats = stats;
  }

private:
  virtual void StartApplication (void)
  {
    m_running = true;
    m_socket = Socket::CreateSocket (GetNode (), PacketSocketFactory::GetTypeId ());
    PacketSocketAddress local;
    local.SetSingleDevice (m_device->GetIfIndex ());
    local.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Bind (local) != 0,
                     "Periodic publisher PacketSocket bind failed");
    PacketSocketAddress remote;
    remote.SetSingleDevice (m_device->GetIfIndex ());
    remote.SetPhysicalAddress (Mac48Address::GetBroadcast ());
    remote.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Connect (remote) != 0,
                     "Periodic publisher PacketSocket connect failed");
    SendFrame ();
  }

  virtual void StopApplication (void)
  {
    m_running = false;
    Simulator::Cancel (m_sendEvent);
    if (m_socket)
      {
        m_socket->Close ();
      }
  }

  void SendFrame (void)
  {
    if (!m_running)
      {
        return;
      }
    PeriodicStreamHeader header;
    header.SetFlowId (m_flowId);
    header.SetSequence (m_sequence);
    NS_ABORT_MSG_IF (m_profile.msduSize < header.GetSerializedSize (),
                     "Periodic stream MSDU is smaller than its compact header");
    Ptr<Packet> packet = Create<Packet> (
      m_profile.msduSize - header.GetSerializedSize ());
    packet->AddHeader (header);
    const uint64_t nowNs = static_cast<uint64_t> (
      Simulator::Now ().GetNanoSeconds ());
    StreamTraceTag trace;
    trace.Set (m_profile.type, m_flowId, m_sequence, nowNs);
    packet->AddPacketTag (trace);
    packet->AddPacketTag (QosTag (m_profile.tid));
    if (m_socket->Send (packet) >= 0)
      {
        m_stats->RecordSent (m_profile.type, m_flowId);
      }
    ++m_sequence;
    m_sendEvent = Simulator::Schedule (m_period,
      &PeriodicStreamPublisher::SendFrame, this);
  }

  uint32_t m_flowId;
  Ptr<NetDevice> m_device;
  Ptr<Socket> m_socket;
  TrafficProfile m_profile;
  Time m_period;
  StreamStatistics *m_stats;
  uint64_t m_sequence;
  bool m_running;
  EventId m_sendEvent;
};

/** Intended receiver for one periodic SV or PTP flow. */
class PeriodicStreamSubscriber : public Application
{
public:
  PeriodicStreamSubscriber () : m_flowId (0), m_stats (0) {}

  void Configure (uint32_t flowId, Ptr<NetDevice> device,
                  const TrafficProfile &profile, StreamStatistics *stats)
  {
    m_flowId = flowId;
    m_device = device;
    m_profile = profile;
    m_stats = stats;
  }

private:
  virtual void StartApplication (void)
  {
    m_socket = Socket::CreateSocket (GetNode (), PacketSocketFactory::GetTypeId ());
    PacketSocketAddress local;
    local.SetSingleDevice (m_device->GetIfIndex ());
    local.SetProtocol (m_profile.protocol);
    NS_ABORT_MSG_IF (m_socket->Bind (local) != 0,
                     "Periodic subscriber PacketSocket bind failed");
    m_socket->SetRecvCallback (MakeCallback (
      &PeriodicStreamSubscriber::Receive, this));
  }

  virtual void StopApplication (void)
  {
    if (m_socket)
      {
        m_socket->Close ();
      }
  }

  void Receive (Ptr<Socket> socket)
  {
    Address from;
    Ptr<Packet> packet;
    while ((packet = socket->RecvFrom (from)))
      {
        PeriodicStreamHeader header;
        StreamTraceTag trace;
        if (packet->GetSize () < header.GetSerializedSize () ||
            !packet->PeekPacketTag (trace))
          {
            continue;
          }
        packet->RemoveHeader (header);
        if (header.GetFlowId () != m_flowId || trace.GetFlowId () != m_flowId ||
            trace.GetMessageType () != m_profile.type ||
            trace.GetSequence () != header.GetSequence ())
          {
            continue;
          }
        const uint64_t nowNs = static_cast<uint64_t> (
          Simulator::Now ().GetNanoSeconds ());
        m_stats->RecordReceived (m_profile.type, m_flowId,
                                 trace.GetTxTimeNs (), nowNs);
      }
  }

  uint32_t m_flowId;
  Ptr<NetDevice> m_device;
  Ptr<Socket> m_socket;
  TrafficProfile m_profile;
  StreamStatistics *m_stats;
};

class PeriodicIedInstaller
{
public:
  PeriodicIedInstaller (StreamStatistics *stats, Time period,
                        Time publisherStart, Time stop)
    : m_stats (stats), m_period (period), m_publisherStart (publisherStart),
      m_stop (stop)
  {
  }

  void Install (const IedPairConfig &config) const
  {
    NS_ABORT_MSG_IF (config.profile.type == MESSAGE_GOOSE,
                     "PeriodicIedInstaller requires SV or PTP traffic");
    Ptr<PeriodicStreamSubscriber> subscriber =
      CreateObject<PeriodicStreamSubscriber> ();
    subscriber->Configure (config.flowId, config.subscriberDevice,
                           config.profile, m_stats);
    config.subscriberNode->AddApplication (subscriber);
    subscriber->SetStartTime (Seconds (0));
    subscriber->SetStopTime (m_stop);

    Ptr<PeriodicStreamPublisher> publisher =
      CreateObject<PeriodicStreamPublisher> ();
    publisher->Configure (config.flowId, config.publisherDevice,
                          config.profile, m_period, m_stats);
    config.publisherNode->AddApplication (publisher);
    publisher->SetStartTime (m_publisherStart);
    publisher->SetStopTime (m_stop);
  }

private:
  StreamStatistics *m_stats;
  Time m_period;
  Time m_publisherStart;
  Time m_stop;
};

/** Global source of synchronized, fixed-size coincident event bursts. */
class CoincidentBurstGenerator : public Object
{
public:
  CoincidentBurstGenerator () : m_running (false), m_count (0)
  {
    m_intervalRv = CreateObject<UniformRandomVariable> ();
    m_selectionRv = CreateObject<UniformRandomVariable> ();
  }

  void Configure (const std::vector<Ptr<GoosePublisher> > &publishers, Time stopTime,
                  double eventMinSeconds, double eventMaxSeconds, uint32_t count)
  {
    m_publishers = publishers;
    m_stopTime = stopTime;
    m_eventMinSeconds = eventMinSeconds;
    m_eventMaxSeconds = eventMaxSeconds;
    m_count = count;
  }

  int64_t AssignStreams (int64_t stream)
  {
    m_intervalRv->SetStream (stream);
    m_selectionRv->SetStream (stream + 1);
    return 2;
  }

  void Start (void)
  {
    m_running = true;
    ScheduleNext ();
  }

  void Stop (void)
  {
    m_running = false;
    Simulator::Cancel (m_event);
  }

private:
  void ScheduleNext (void)
  {
    const Time delay = Seconds (m_intervalRv->GetValue (m_eventMinSeconds,
                                                        m_eventMaxSeconds));
    if (Simulator::Now () + delay < m_stopTime)
      {
        m_event = Simulator::Schedule (delay, &CoincidentBurstGenerator::Fire, this);
      }
  }

  void Fire (void)
  {
    if (!m_running || m_publishers.empty ())
      {
        return;
      }

    std::vector<uint32_t> available;
    for (uint32_t i = 0; i < m_publishers.size (); ++i)
      {
        available.push_back (i);
      }

    // Partial Fisher-Yates shuffle: gives a unique, uniform subset.
    for (uint32_t i = 0; i < m_count; ++i)
      {
        const uint32_t j = m_selectionRv->GetInteger (i, available.size () - 1);
        std::swap (available[i], available[j]);
        m_publishers[available[i]]->TriggerPhysicalEvent (EVENT_COINCIDENT);
      }
    ScheduleNext ();
  }

  bool m_running;
  Time m_stopTime;
  EventId m_event;
  std::vector<Ptr<GoosePublisher> > m_publishers;
  Ptr<UniformRandomVariable> m_intervalRv;
  Ptr<UniformRandomVariable> m_selectionRv;
  double m_eventMinSeconds;
  double m_eventMaxSeconds;
  uint32_t m_count;
};

} // anonymous namespace

int
main (int argc, char *argv[])
{
  double simTime = 3600.0;
  uint32_t gooseSize = 200;
  double t0Ms = 10000.0;
  double t1Ms = 4.0;
  uint64_t beaconIntervalUs = 102400;
  double rho = 100.0;
  uint32_t seed = 1;
  uint32_t nPairs = 10;
  double publisherProcessingMs = 0.0;
  double subscriberProcessingMs = 0.0;
  bool enableGooseEvents = true;
  double eventMinSeconds = DEFAULT_EVENT_MIN_SECONDS;
  double eventMaxSeconds = DEFAULT_EVENT_MAX_SECONDS;
  uint32_t coincidentIeds = 2;
  bool enableSv = false;
  uint32_t nSvPairs = 1;
  uint32_t svSize = 140;
  double svRateHz = 4800.0;
  uint32_t svTid = 7;
  bool enablePtp = false;
  uint32_t ptpSize = 255;
  double ptpPeriodMs = 1000.0;
  uint32_t ptpTid = 3;
  std::string csvOut = "goose_edca_latency_results.csv";
  std::string ttCsvOut = "goose_edca_tt_compliance.csv";
  std::string streamCsvOut = "iec61850_stream_metrics.csv";

  CommandLine cmd;
  cmd.AddValue ("simTime", "Total simulation duration in seconds (includes 5 s warmup)", simTime);
  cmd.AddValue ("gooseSize", "GOOSE MSDU size in bytes before LLC/SNAP and 802.11 overhead", gooseSize);
  cmd.AddValue ("T0", "Steady-state heartbeat period in milliseconds", t0Ms);
  cmd.AddValue ("T1", "Initial event retransmission interval in milliseconds", t1Ms);
  cmd.AddValue ("BeaconInterval", "AP beacon interval in microseconds", beaconIntervalUs);
  cmd.AddValue ("rho", "Maximum sensor/actuator distance from AP in metres", rho);
  cmd.AddValue ("seed", "ns-3 global RNG seed", seed);
  cmd.AddValue ("nPairs", "Number of sensor--actuator IED pairs", nPairs);
  cmd.AddValue ("publisherProcessingMs", "IED event-to-MAC processing delay in milliseconds", publisherProcessingMs);
  cmd.AddValue ("subscriberProcessingMs", "IED receive-to-application processing delay in milliseconds", subscriberProcessingMs);
  cmd.AddValue ("enableGooseEvents", "Enable random independent and coincident GOOSE state changes", enableGooseEvents);
  cmd.AddValue ("eventMin", "Minimum random GOOSE event interval in seconds", eventMinSeconds);
  cmd.AddValue ("eventMax", "Maximum random GOOSE event interval in seconds", eventMaxSeconds);
  cmd.AddValue ("coincidentIeds", "Exact simultaneous GOOSE publishers; 0 disables coincident events", coincidentIeds);
  cmd.AddValue ("enableSv", "Enable periodic Sampled Values traffic", enableSv);
  cmd.AddValue ("nSvPairs", "Number of SV publisher/subscriber pairs", nSvPairs);
  cmd.AddValue ("svSize", "SV MSDU size in bytes before LLC/SNAP and 802.11 overhead", svSize);
  cmd.AddValue ("svRate", "SV frames per second per publisher", svRateHz);
  cmd.AddValue ("svTid", "SV IEEE 802.11 user priority (0..7)", svTid);
  cmd.AddValue ("enablePtp", "Enable periodic PTP background traffic", enablePtp);
  cmd.AddValue ("ptpSize", "PTP MSDU size in bytes before LLC/SNAP and 802.11 overhead", ptpSize);
  cmd.AddValue ("ptpPeriod", "PTP frame period in milliseconds", ptpPeriodMs);
  cmd.AddValue ("ptpTid", "PTP IEEE 802.11 user priority (0..7)", ptpTid);
  cmd.AddValue ("csvOut", "Per-event CSV output path", csvOut);
  cmd.AddValue ("ttCsvOut", "IEC 61850 TT compliance CSV output path", ttCsvOut);
  cmd.AddValue ("streamCsvOut", "Per-flow GOOSE/SV/PTP response-time CSV output path", streamCsvOut);
  cmd.Parse (argc, argv);

  NS_ABORT_MSG_IF (simTime <= WARMUP_SECONDS, "--simTime must be greater than the 5 s warmup");
  NS_ABORT_MSG_IF (gooseSize < 16, "--gooseSize must be at least 16 bytes");
  NS_ABORT_MSG_IF (t0Ms <= 0.0 || t1Ms <= 0.0 || t1Ms >= t0Ms,
                   "Require 0 < T1 < T0");
  NS_ABORT_MSG_IF (rho < 0.0, "--rho cannot be negative");
  NS_ABORT_MSG_IF (nPairs < 1, "--nPairs must be at least 1");
  NS_ABORT_MSG_IF (publisherProcessingMs < 0.0 || subscriberProcessingMs < 0.0,
                   "IED processing delays cannot be negative");
  NS_ABORT_MSG_IF (eventMinSeconds <= 0.0 || eventMaxSeconds < eventMinSeconds,
                   "Require 0 < eventMin <= eventMax");
  NS_ABORT_MSG_IF (coincidentIeds > nPairs,
                   "--coincidentIeds cannot exceed --nPairs");
  NS_ABORT_MSG_IF (enableSv && nSvPairs < 1, "--nSvPairs must be at least 1");
  NS_ABORT_MSG_IF (svSize < 12 || svRateHz <= 0.0 || svTid > 7,
                   "Require svSize >= 12, svRate > 0 and svTid in 0..7");
  NS_ABORT_MSG_IF (ptpSize < 12 || ptpPeriodMs <= 0.0 || ptpTid > 7,
                   "Require ptpSize >= 12, ptpPeriod > 0 and ptpTid in 0..7");

  RngSeedManager::SetSeed (seed);
  RngSeedManager::SetRun (1);
  Time::SetResolution (Time::NS);

  NodeContainer apNode;
  NodeContainer sensorNodes;
  NodeContainer actuatorNodes;
  NodeContainer svPublisherNodes;
  NodeContainer svSubscriberNodes;
  NodeContainer ptpPublisherNodes;
  NodeContainer ptpSubscriberNodes;
  apNode.Create (1);
  sensorNodes.Create (nPairs);
  actuatorNodes.Create (nPairs);
  if (enableSv)
    {
      svPublisherNodes.Create (nSvPairs);
      svSubscriberNodes.Create (nSvPairs);
    }
  if (enablePtp)
    {
      ptpPublisherNodes.Create (1);
      ptpSubscriberNodes.Create (1);
    }

  // AP at the origin; all 2*nPairs STAs are uniform over a disc of radius rho.
  MobilityHelper apMobility;
  Ptr<ListPositionAllocator> apPosition = CreateObject<ListPositionAllocator> ();
  apPosition->Add (Vector (0.0, 0.0, 0.0));
  apMobility.SetPositionAllocator (apPosition);
  apMobility.SetMobilityModel ("ns3::ConstantPositionMobilityModel");
  apMobility.Install (apNode);

  MobilityHelper staMobility;
  std::ostringstream rhoText;
  rhoText << rho;
  staMobility.SetPositionAllocator ("ns3::UniformDiscPositionAllocator",
                                    "X", StringValue ("0.0"),
                                    "Y", StringValue ("0.0"),
                                    "rho", StringValue (rhoText.str ())); 
  staMobility.SetMobilityModel ("ns3::ConstantPositionMobilityModel");
  NodeContainer allStas;
  allStas.Add (sensorNodes);
  allStas.Add (actuatorNodes);
  allStas.Add (svPublisherNodes);
  allStas.Add (svSubscriberNodes);
  allStas.Add (ptpPublisherNodes);
  allStas.Add (ptpSubscriberNodes);
  staMobility.Install (allStas);

  // Start with an empty channel helper.  Default() already installs a loss
  // model; adding another one would chain the losses and attenuate every frame
  // twice.
  YansWifiChannelHelper channel;
  channel.SetPropagationDelay ("ns3::ConstantSpeedPropagationDelayModel");
  channel.AddPropagationLoss ("ns3::LogDistancePropagationLossModel",
                              "Exponent", DoubleValue (3.0));

  YansWifiPhyHelper phy = YansWifiPhyHelper::Default ();
  phy.SetChannel (channel.Create ());
  phy.SetErrorRateModel ("ns3::YansErrorRateModel");
  phy.Set ("ChannelWidth", UintegerValue (2));
  phy.Set ("TxPowerStart", DoubleValue (30.0));
  phy.Set ("TxPowerEnd", DoubleValue (30.0));
  phy.Set ("TxPowerLevels", UintegerValue (1));
  phy.Set ("RxGain", DoubleValue (3.0));
  phy.Set ("ShortGuardEnabled", BooleanValue (false));
  phy.Set ("S1g1MfieldEnabled", BooleanValue (false));

  WifiHelper wifi = WifiHelper::Default ();
  wifi.SetStandard (WIFI_PHY_STANDARD_80211ah);
  wifi.SetRemoteStationManager ("ns3::ConstantRateWifiManager",
                                "DataMode", StringValue ("OfdmRate7_8MbpsBW2MHz"),
                                "ControlMode", StringValue ("OfdmRate650KbpsBW2MHz"));

  // S1gWifiMacHelper enables the fork's S1G capability and the four QoS/EDCA
  // queues.  An empty RPS is advertised by the patched AP code.
  S1gWifiMacHelper mac = S1gWifiMacHelper::Default ();
  const Ssid ssid = Ssid ("iec61850-goose-edca");
  mac.SetType ("ns3::StaWifiMac",
               "Ssid", SsidValue (ssid),
               "ActiveProbing", BooleanValue (false),
               "QosSupported", BooleanValue (true),
               "S1gSupported", BooleanValue (true));
  NetDeviceContainer sensorDevices = wifi.Install (phy, mac, sensorNodes);
  NetDeviceContainer actuatorDevices = wifi.Install (phy, mac, actuatorNodes);
  NetDeviceContainer svPublisherDevices;
  NetDeviceContainer svSubscriberDevices;
  NetDeviceContainer ptpPublisherDevices;
  NetDeviceContainer ptpSubscriberDevices;
  if (enableSv)
    {
      svPublisherDevices = wifi.Install (phy, mac, svPublisherNodes);
      svSubscriberDevices = wifi.Install (phy, mac, svSubscriberNodes);
    }
  if (enablePtp)
    {
      ptpPublisherDevices = wifi.Install (phy, mac, ptpPublisherNodes);
      ptpSubscriberDevices = wifi.Install (phy, mac, ptpSubscriberNodes);
    }

  mac.SetType ("ns3::ApWifiMac",
               "Ssid", SsidValue (ssid),
               "BeaconInterval", TimeValue (MicroSeconds (beaconIntervalUs)),
               "QosSupported", BooleanValue (true),
               "S1gSupported", BooleanValue (true),
               "NRawStations", UintegerValue (0),
               "SlotNum", UintegerValue (0),
               "PageSlicingActivated", BooleanValue (false));
  NetDeviceContainer apDevice = wifi.Install (phy, mac, apNode);

  // Configure the actual centre-frequency base after Install(), because this
  // old PHY's Configure80211ah() resets it to 900 MHz during installation.
  NetDeviceContainer allDevices;
  allDevices.Add (sensorDevices);
  allDevices.Add (actuatorDevices);
  allDevices.Add (svPublisherDevices);
  allDevices.Add (svSubscriberDevices);
  allDevices.Add (ptpPublisherDevices);
  allDevices.Add (ptpSubscriberDevices);
  allDevices.Add (apDevice);
  for (uint32_t i = 0; i < allDevices.GetN (); ++i)
    {
      Ptr<WifiNetDevice> wifiDevice = DynamicCast<WifiNetDevice> (allDevices.Get (i));
      wifiDevice->GetPhy ()->SetFrequency (868);
      wifiDevice->GetPhy ()->SetChannelNumber (0);
    }
  wifi.AssignStreams (allDevices, 10);

  // PacketSocketHelper is the complete protocol-stack installation.  No IP.
  PacketSocketHelper packetSocket;
  packetSocket.Install (allStas);

  StreamStatistics streamStatistics;
  GooseStatistics statistics;
  statistics.SetStreamStatistics (&streamStatistics);
  std::vector<Ptr<GoosePublisher> > publishers;
  const Time stopTime = Seconds (simTime);
  int64_t nextStream = 1000;
  const TrafficProfile gooseProfile = TrafficProfile::Goose (
    gooseSize, Seconds (publisherProcessingMs / 1000.0),
    Seconds (subscriberProcessingMs / 1000.0));

  // The GOOSE population remains data-driven and is always present.
  std::vector<IedPairConfig> iedPairs;
  for (uint32_t i = 0; i < nPairs; ++i)
    {
      IedPairConfig config;
      config.flowId = i + 1;
      config.publisherNode = sensorNodes.Get (i);
      config.publisherDevice = sensorDevices.Get (i);
      config.subscriberNode = actuatorNodes.Get (i);
      config.subscriberDevice = actuatorDevices.Get (i);
      config.profile = gooseProfile;
      iedPairs.push_back (config);
      streamStatistics.RegisterFlow (MESSAGE_GOOSE, config.flowId,
        gooseProfile.tid, gooseProfile.msduSize, MilliSeconds (t0Ms));
    }

  GooseIedInstaller iedInstaller (&statistics, Seconds (t0Ms / 1000.0),
    Seconds (t1Ms / 1000.0), Seconds (WARMUP_SECONDS), stopTime,
    enableGooseEvents, eventMinSeconds, eventMaxSeconds);
  for (uint32_t i = 0; i < iedPairs.size (); ++i)
    {
      publishers.push_back (iedInstaller.Install (iedPairs[i], nextStream));
      ++nextStream; // GoosePublisher consumes exactly one deterministic stream.
    }

  if (enableSv)
    {
      const Time svPeriod = Seconds (1.0 / svRateHz);
      const TrafficProfile svProfile = TrafficProfile::SampledValues (
        svSize, static_cast<uint8_t> (svTid), NanoSeconds (0), NanoSeconds (0));
      PeriodicIedInstaller svInstaller (&streamStatistics, svPeriod,
        Seconds (WARMUP_SECONDS), stopTime);
      for (uint32_t i = 0; i < nSvPairs; ++i)
        {
          IedPairConfig config;
          config.flowId = i + 1;
          config.publisherNode = svPublisherNodes.Get (i);
          config.publisherDevice = svPublisherDevices.Get (i);
          config.subscriberNode = svSubscriberNodes.Get (i);
          config.subscriberDevice = svSubscriberDevices.Get (i);
          config.profile = svProfile;
          streamStatistics.RegisterFlow (MESSAGE_SAMPLED_VALUES, config.flowId,
            svProfile.tid, svProfile.msduSize, svPeriod);
          svInstaller.Install (config);
        }
    }

  if (enablePtp)
    {
      const Time ptpPeriod = MilliSeconds (ptpPeriodMs);
      const TrafficProfile ptpProfile = TrafficProfile::Ptp (
        ptpSize, static_cast<uint8_t> (ptpTid));
      IedPairConfig config;
      config.flowId = 1;
      config.publisherNode = ptpPublisherNodes.Get (0);
      config.publisherDevice = ptpPublisherDevices.Get (0);
      config.subscriberNode = ptpSubscriberNodes.Get (0);
      config.subscriberDevice = ptpSubscriberDevices.Get (0);
      config.profile = ptpProfile;
      streamStatistics.RegisterFlow (MESSAGE_PTP, config.flowId,
        ptpProfile.tid, ptpProfile.msduSize, ptpPeriod);
      PeriodicIedInstaller ptpInstaller (&streamStatistics, ptpPeriod,
        Seconds (WARMUP_SECONDS), stopTime);
      ptpInstaller.Install (config);
    }

  Ptr<CoincidentBurstGenerator> bursts;
  if (enableGooseEvents && coincidentIeds > 0)
    {
      bursts = CreateObject<CoincidentBurstGenerator> ();
      bursts->Configure (publishers, stopTime, eventMinSeconds, eventMaxSeconds,
                         coincidentIeds);
      bursts->AssignStreams (nextStream);
      Simulator::Schedule (Seconds (WARMUP_SECONDS),
        &CoincidentBurstGenerator::Start, bursts);
      Simulator::Schedule (stopTime, &CoincidentBurstGenerator::Stop, bursts);
    }

  std::cout << "Protocol-faithful GOOSE latency model over 802.11ah pure EDCA\n"
            << "  topology: 1 AP, " << nPairs << " sensor STAs, " << nPairs
            << " actuator STAs\n"
            << "  PHY: 868 MHz, 2 MHz, data=OfdmRate7_8MbpsBW2MHz, control=OfdmRate650KbpsBW2MHz\n"
            << "  MAC: QoS AC_VO (TID 6), RAW disabled, TIM sleep disabled\n"
            << "  GOOSE MSDU=" << gooseSize << " bytes, IED processing="
            << publisherProcessingMs << "+" << subscriberProcessingMs << " ms\n"
            << "  GOOSE events=" << (enableGooseEvents ? "enabled" : "disabled")
            << ", interval=" << eventMinSeconds << ".." << eventMaxSeconds
            << " s, simultaneous publishers=" << coincidentIeds << "\n";
  std::cout << "  SV=" << (enableSv ? "enabled" : "disabled");
  if (enableSv)
    {
      std::cout << ", pairs=" << nSvPairs << ", rate=" << svRateHz << " frame/s";
    }
  std::cout << "\n  PTP=" << (enablePtp ? "enabled" : "disabled");
  if (enablePtp)
    {
      std::cout << ", period=" << ptpPeriodMs << " ms";
    }
  std::cout << "\n  warmup=" << WARMUP_SECONDS << " s, simTime=" << simTime << " s\n";

  Simulator::Stop (stopTime);
  Simulator::Run ();
  statistics.WriteCsv (csvOut);
  statistics.WriteTtComplianceCsv (ttCsvOut);
  streamStatistics.WriteCsv (streamCsvOut);
  statistics.PrintSummary ();
  streamStatistics.PrintSummary ();
  Simulator::Destroy ();

  std::cout << "Per-event CSV written to: " << csvOut << std::endl;
  std::cout << "TT compliance CSV written to: " << ttCsvOut << std::endl;
  std::cout << "Stream metrics CSV written to: " << streamCsvOut << std::endl;
  return 0;
}

