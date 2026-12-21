/* -*- Mode:C++; c-file-style:"gnu"; indent-tabs-mode:nil; -*- */
/*
 * Reusable IEC 61850 traffic-model definitions for the HaLow experiments.
 *
 * This file deliberately separates three concepts:
 *   - the represented service (GOOSE, Sampled Values, or PTP background),
 *   - the radio traffic profile (protocol number, MSDU size and user priority),
 *   - the two IED endpoints that own a publisher/subscriber flow.
 *
 * The installed periodic applications reuse TrafficProfile, IedPairConfig,
 * PacketSocket transport and zero-airtime latency tags without changing the
 * IEEE 802.11ah topology code.
 */

#ifndef IEC61850_TRAFFIC_MODEL_H
#define IEC61850_TRAFFIC_MODEL_H

#include "ns3/core-module.h"
#include "ns3/network-module.h"

#include <string>

namespace ns3 {
namespace iec61850 {

static const uint16_t GOOSE_PROTOCOL = 0x88B8;
static const uint16_t SAMPLED_VALUES_PROTOCOL = 0x88BA;
static const uint16_t PTP_PROTOCOL = 0x88F7;

enum MessageType
{
  MESSAGE_GOOSE,
  MESSAGE_SAMPLED_VALUES,
  MESSAGE_PTP
};

enum EventKind
{
  EVENT_INDEPENDENT,
  EVENT_COINCIDENT
};

inline std::string
EventKindToString (EventKind kind)
{
  return kind == EVENT_COINCIDENT ? "coincident" : "independent";
}

/**
 * Network-relevant representation of one IEC 61850 traffic class.
 *
 * msduSize is the Packet size handed to WifiNetDevice, before LLC/SNAP and
 * IEEE 802.11 MAC/PHY overhead.  It includes the compact simulation header.
 * Keeping this explicit makes frame-size sweeps reproducible without requiring
 * BER encoding, whose values do not otherwise change EDCA or PHY timing.
 */
struct TrafficProfile
{
  TrafficProfile ()
    : type (MESSAGE_GOOSE), protocol (GOOSE_PROTOCOL), msduSize (200), tid (6),
      publisherProcessingDelay (NanoSeconds (0)),
      subscriberProcessingDelay (NanoSeconds (0))
  {
  }

  static TrafficProfile Goose (uint32_t size, Time publisherDelay,
                               Time subscriberDelay)
  {
    TrafficProfile p;
    p.type = MESSAGE_GOOSE;
    p.name = "GOOSE";
    p.protocol = GOOSE_PROTOCOL;
    p.msduSize = size;
    p.tid = 6; // IEEE 802.11 user priority 6 -> AC_VO.
    p.publisherProcessingDelay = publisherDelay;
    p.subscriberProcessingDelay = subscriberDelay;
    return p;
  }

  /** Traffic metadata for the optional periodic Sampled Values load model. */
  static TrafficProfile SampledValues (uint32_t size, uint8_t userPriority,
                                       Time publisherDelay, Time subscriberDelay)
  {
    TrafficProfile p;
    p.type = MESSAGE_SAMPLED_VALUES;
    p.name = "SampledValues";
    p.protocol = SAMPLED_VALUES_PROTOCOL;
    p.msduSize = size;
    p.tid = userPriority;
    p.publisherProcessingDelay = publisherDelay;
    p.subscriberProcessingDelay = subscriberDelay;
    return p;
  }

  static TrafficProfile Ptp (uint32_t size, uint8_t userPriority)
  {
    TrafficProfile p;
    p.type = MESSAGE_PTP;
    p.name = "PTP";
    p.protocol = PTP_PROTOCOL;
    p.msduSize = size;
    p.tid = userPriority;
    p.publisherProcessingDelay = NanoSeconds (0);
    p.subscriberProcessingDelay = NanoSeconds (0);
    return p;
  }

  MessageType type;
  std::string name;
  uint16_t protocol;
  uint32_t msduSize;
  uint8_t tid;
  Time publisherProcessingDelay;
  Time subscriberProcessingDelay;
};

/** Data-driven description of one publisher IED -> subscriber IED flow. */
struct IedPairConfig
{
  uint32_t flowId;
  Ptr<Node> publisherNode;
  Ptr<NetDevice> publisherDevice;
  Ptr<Node> subscriberNode;
  Ptr<NetDevice> subscriberDevice;
  TrafficProfile profile;
};

/**
 * Simulator-only metadata.  It is a packet tag, not part of the modeled PDU,
 * so latency instrumentation does not consume radio bytes or alter airtime.
 */
class LatencyTraceTag : public Tag
{
public:
  LatencyTraceTag ()
    : m_eventStartNs (0), m_txTimeNs (0), m_eventKind (EVENT_INDEPENDENT),
      m_eventFrame (false)
  {
  }

  static TypeId GetTypeId (void)
  {
    static TypeId tid = TypeId ("ns3::iec61850::LatencyTraceTag")
      .SetParent<Tag> ()
      .AddConstructor<LatencyTraceTag> ();
    return tid;
  }

  virtual TypeId GetInstanceTypeId (void) const { return GetTypeId (); }
  virtual uint32_t GetSerializedSize (void) const { return 18; }

  virtual void Serialize (TagBuffer buffer) const
  {
    buffer.WriteU64 (m_eventStartNs);
    buffer.WriteU64 (m_txTimeNs);
    buffer.WriteU8 (static_cast<uint8_t> (m_eventKind));
    buffer.WriteU8 (m_eventFrame ? 1 : 0);
  }

  virtual void Deserialize (TagBuffer buffer)
  {
    m_eventStartNs = buffer.ReadU64 ();
    m_txTimeNs = buffer.ReadU64 ();
    m_eventKind = static_cast<EventKind> (buffer.ReadU8 ());
    m_eventFrame = buffer.ReadU8 () != 0;
  }

  virtual void Print (std::ostream &os) const
  {
    os << "eventStartNs=" << m_eventStartNs << " txTimeNs=" << m_txTimeNs
       << " kind=" << EventKindToString (m_eventKind)
       << " eventFrame=" << m_eventFrame;
  }

  void Set (uint64_t eventStartNs, uint64_t txTimeNs, EventKind kind,
            bool eventFrame)
  {
    m_eventStartNs = eventStartNs;
    m_txTimeNs = txTimeNs;
    m_eventKind = kind;
    m_eventFrame = eventFrame;
  }

  uint64_t GetEventStartNs (void) const { return m_eventStartNs; }
  uint64_t GetTxTimeNs (void) const { return m_txTimeNs; }
  EventKind GetEventKind (void) const { return m_eventKind; }
  bool IsEventFrame (void) const { return m_eventFrame; }

private:
  uint64_t m_eventStartNs;
  uint64_t m_txTimeNs;
  EventKind m_eventKind;
  bool m_eventFrame;
};

/** Zero-airtime identity and release timestamp for every measured stream frame. */
class StreamTraceTag : public Tag
{
public:
  StreamTraceTag ()
    : m_messageType (MESSAGE_GOOSE), m_flowId (0), m_sequence (0), m_txTimeNs (0)
  {
  }

  static TypeId GetTypeId (void)
  {
    static TypeId tid = TypeId ("ns3::iec61850::StreamTraceTag")
      .SetParent<Tag> ()
      .AddConstructor<StreamTraceTag> ();
    return tid;
  }

  virtual TypeId GetInstanceTypeId (void) const { return GetTypeId (); }
  virtual uint32_t GetSerializedSize (void) const { return 21; }

  virtual void Serialize (TagBuffer buffer) const
  {
    buffer.WriteU8 (static_cast<uint8_t> (m_messageType));
    buffer.WriteU32 (m_flowId);
    buffer.WriteU64 (m_sequence);
    buffer.WriteU64 (m_txTimeNs);
  }

  virtual void Deserialize (TagBuffer buffer)
  {
    m_messageType = static_cast<MessageType> (buffer.ReadU8 ());
    m_flowId = buffer.ReadU32 ();
    m_sequence = buffer.ReadU64 ();
    m_txTimeNs = buffer.ReadU64 ();
  }

  virtual void Print (std::ostream &os) const
  {
    os << "type=" << static_cast<uint32_t> (m_messageType)
       << " flowId=" << m_flowId << " sequence=" << m_sequence
       << " txTimeNs=" << m_txTimeNs;
  }

  void Set (MessageType type, uint32_t flowId, uint64_t sequence, uint64_t txTimeNs)
  {
    m_messageType = type;
    m_flowId = flowId;
    m_sequence = sequence;
    m_txTimeNs = txTimeNs;
  }

  MessageType GetMessageType (void) const { return m_messageType; }
  uint32_t GetFlowId (void) const { return m_flowId; }
  uint64_t GetSequence (void) const { return m_sequence; }
  uint64_t GetTxTimeNs (void) const { return m_txTimeNs; }

private:
  MessageType m_messageType;
  uint32_t m_flowId;
  uint64_t m_sequence;
  uint64_t m_txTimeNs;
};

} // namespace iec61850
} // namespace ns3

#endif // IEC61850_TRAFFIC_MODEL_H
