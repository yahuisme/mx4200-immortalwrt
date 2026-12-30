/* ImmortalWrt b84931d5: qca_ppe_flow_offload.c excerpts */

/* The device outside the switch whose size bounds the one a flow leaves at, or
 * 0: the one it is handed to, or for an upload the uplink that device hands it
 * on to. A flow whose headers the PPE pushes leaves at its port's size alone.
 */
static int ppe_flow_size_ifindex(struct qca_ppe_priv *priv,
				 const struct ppe_flow_entry *entry)
{

static int ppe_flow_egress_path(struct qca_ppe_priv *priv,
				struct ppe_flow_data *data,
				struct ppe_flow_entry *entry, int port,
				int nh_port, bool push, bool snat, bool dnat,
				u32 *nh)
{
	u32 words[PPE_NEXTHOP_WORDS] = {};
	struct dsa_port *odp;
	int eg_l3_if, ifindex, ret;
	u32 eg_mtu;
	u64 mac;

	mac = ether_addr_to_u64(data->eth.h_source);
	ppe_entry_set(words, PPE_EG_L3_IF_MAC_OFF, PPE_EG_L3_IF_MAC_LEN, mac);
	if (data->pppoe_valid && push) {
		ppe_entry_set(words, PPE_EG_L3_IF_SESSION_OFF,
			      PPE_EG_L3_IF_SESSION_LEN, data->pppoe_sid);
		ppe_entry_set(words, PPE_EG_L3_IF_PPPOE_EN_OFF,
			      PPE_EG_L3_IF_PPPOE_EN_LEN, 1);
	}
	/* The size a routed frame leaves at, which the hardware compares before
	 * it egresses and sends the frame to the CPU when it does not fit. The
	 * port's mtu carries one mac header and the vlan tag the nexthop pushes;
	 * a pppoe session header rides inside that mtu rather than on top of it.
	 * It joins the key because two interfaces sharing a source address need
	 * separate entries when they do not share a size.
	 */
	odp = dsa_to_port(&priv->ds, port);
	eg_mtu = odp->user->mtu + ETH_HLEN +
		 (data->vlan_valid && push ? VLAN_HLEN : 0);
	/* A flow handed to a host device leaves at that device's size: the
	 * uplink's, which for PPPoE is under the port's, or for a flow routed
	 * out of the CPU port the size of the device outside the switch, not
	 * that of the conduit standing for the port. A larger frame then takes
	 * the host's path, which fragments it or answers with ICMP.
	 */
	ifindex = ppe_flow_size_ifindex(priv, entry);
	if (ifindex) {
		struct net_device *ul;

		rcu_read_lock();
		ul = dev_get_by_index_rcu(&init_net, ifindex);
		if (ul)
			eg_mtu = min_t(u32, eg_mtu, ul->mtu + ETH_HLEN);
		rcu_read_unlock();
	}
	words[PPE_EG_L3_IF_WORDS] = eg_mtu;
